"""Opt-in live verification. Use fresh isolated tenant resources and synthetic data."""
import argparse
import base64
from contextlib import closing
import io
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import UUID, uuid4

from azure.identity import AzureCliCredential
from azure.storage.blob import BlobServiceClient
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytds

from infra.deploy import outputs, sql
from synapse.retail import generate


def poll(read, ready, timeout, description):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        value = read()
        if ready(value):
            print(f"{description}: {time.monotonic() - start:.2f}s")
            return value
        time.sleep(3)
    raise SystemExit(f"Timed out waiting for {description}")


def scoped_read(cfg, mode, subscription):
    seed = generate()
    identities = [
        ("South", "SYNAPSEIQ_SQL_SOUTH_AZ_CONFIG"),
        ("North", "SYNAPSEIQ_SQL_NORTH_AZ_CONFIG"),
    ]
    for region, env in identities:
        path = os.environ[env]
        token = subprocess.check_output(
            ["az", "account", "get-access-token", "--subscription", subscription,
             "--resource", "https://database.windows.net/", "--query", "accessToken", "-o", "tsv"],
            text=True, env={**os.environ, "AZURE_CONFIG_DIR": path},
        ).strip()

        class TokenCredential:
            def get_token(self, scope):
                return type("AccessToken", (), {"token": token})()

        endpoint = cfg["sqlHost"] if mode == "serverless" else f"{cfg['workspaceName']}.sql.azuresynapse.net"
        db = cfg["sqlDatabase"] if mode == "serverless" else cfg["dedicatedPool"]
        with closing(sql(endpoint, db, TokenCredential())) as connection:
            cursor = connection.cursor()
            cursor.execute("SELECT DISTINCT region FROM curated.orders")
            assert {row[0] for row in cursor.fetchall()} == {region}
            cursor.execute("SELECT COUNT_BIG(*), COUNT(DISTINCT customer_id) FROM curated.orders")
            orders = [row for row in seed["orders"] if row["region"] == region]
            returns = [row for row in seed["returns"] if row["region"] == region]
            assert cursor.fetchone() == (len(orders), len({row["customer_id"] for row in orders}))
            gross = sum(row["order_amount"] for row in orders)
            refunded = sum(row["refund_amount"] for row in returns)
            cursor.execute("""
                SELECT region, COUNT_BIG(*), SUM(order_amount), SUM(refund_amount),
                       SUM(net_amount), SUM(returned_flag), SUM(return_count)
                FROM curated.order_facts GROUP BY region
            """)
            assert cursor.fetchall() == [(region, len(orders), gross, refunded, gross - refunded,
                                          len({row["order_id"] for row in returns}), len(returns))]
            cursor.execute("""
                SELECT region, COUNT_BIG(*), COUNT(DISTINCT order_id), SUM(refund_amount)
                FROM curated.return_facts GROUP BY region
            """)
            assert cursor.fetchall() == [(region, len(returns), len({row["order_id"] for row in returns}), refunded)]
            for view in ("order_facts", "return_facts"):
                cursor.execute("""
                    SELECT COUNT_BIG(*) FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = 'curated' AND TABLE_NAME = %s AND COLUMN_NAME = 'customer_id'
                """, (view,))
                assert cursor.fetchone() == (0,)
            cursor.execute("SELECT email, phone FROM curated.customers")
            for email, phone in cursor.fetchall():
                assert email != "" and phone != ""
                assert not email.endswith("@example.invalid") and not phone.startswith("+1-202-555-")
            restricted_reads = ["SELECT TOP 1 principal FROM access_policy.regional_access"]
            if mode == "serverless":
                restricted_reads = [
                    "SELECT TOP 1 email FROM raw_retail.customers",
                    "SELECT TOP 1 * FROM OPENROWSET(BULK 'seed/v1/customers.parquet', "
                    "DATA_SOURCE='RetailLake', FORMAT='PARQUET') AS rows",
                ]
            for restricted in restricted_reads:
                try:
                    cursor.execute(restricted)
                except pytds.Error:
                    pass
                else:
                    raise AssertionError("Reader could bypass a restricted view")
    print(f"{mode}: North/South fact grains, distinct counts, row restrictions, masking and direct source denial passed")


def workflows(cfg, backend_url, azure_credential, catalog_token, backend_token):
    workspace = cfg["workspaceId"]
    function_url = cfg["notifierUrl"]
    actor = "synthetic-verifier"
    route = "~" + base64.urlsafe_b64encode(workspace.encode()).decode().rstrip("=")
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        def api(base, path, token, method="GET", body=None):
            response = client.request(method, base + path, json=body, headers={"Authorization": "Bearer " + token})
            if response.is_error:
                raise SystemExit(f"Live verification request failed: {method} {path} HTTP {response.status_code}")
            return response.json()

        def dev(method, path, body=None):
            token = azure_credential.get_token("https://dev.azuresynapse.net/.default").token
            return api(f"https://{cfg['workspaceName']}.dev.azuresynapse.net", path + "?api-version=2020-12-01",
                       token, method, body)

        def run_pipeline(name):
            run_id = dev("POST", f"/pipelines/{name}/createRun", {})["runId"]
            def pipeline_status():
                status = dev("GET", f"/pipelineruns/{run_id}")["status"]
                if status in ("Failed", "Cancelled"):
                    raise SystemExit(f"{name} ended {status} (run {run_id})")
                return status
            poll(pipeline_status, lambda status: status == "Succeeded", 240, name)
            return run_id

        def tools():
            reply = api(backend_url, f"/v1/workspaces/{route}/tools", backend_token)
            return {tool["name"] for tool in reply["tools"]}

        def job(op, params):
            jid = str(uuid4())
            request = dict(workspace_id=workspace, job_id=jid, actor=actor, correlation_id=jid,
                           operation=op, parameters=params)
            first = api(function_url, "/api/jobs", catalog_token, "POST", request)
            replay = api(function_url, "/api/jobs", catalog_token, "POST", request)
            assert first["job_id"] == replay["job_id"] == jid

            def read():
                value = api(function_url, f"/api/jobs/{jid}", catalog_token)
                if value["state"] in ("failed", "cancelled"):
                    raise SystemExit(f"{op} ended {value['state']} (job {jid}, run {value['source_run_id']})")
                return value

            value = poll(read, lambda response: response["state"] == "published", 1800, op)
            assert value["workspace_id"] == workspace and value["source_run_id"] and value["correlation_id"] == jid
            return value["result"]

        # Run removal on a disposable workspace to assert the tool transitions from absent to present.
        run_pipeline("pl_remove_returns")
        poll(tools, lambda names: "query_returns_nov" not in names, 120, "catalog tool removal")
        run_pipeline("pl_ingest_returns")
        poll(tools, lambda names: "query_returns_nov" in names, 120, "catalog tool discovery after pipeline")
        suffix = uuid4().hex[:10]
        vendor = f"vendor_smoke_{suffix}"
        data = io.BytesIO()
        pq.write_table(pa.Table.from_pylist([{"vendor_id": 1, "region": "South", "units": 3}]), data)
        lake = BlobServiceClient(f"https://{cfg['lakeAccount']}.blob.core.windows.net", azure_credential)
        lake.get_blob_client("landing", f"{vendor}.parquet").upload_blob(data.getvalue(), overwrite=False)
        poll(tools, lambda names: any(name.endswith(vendor) for name in names), 180, "Event Grid file onboarding")
        model = job("train", {"dataset": "curated.model_training"})
        version = model["model_version"]
        assert model["signature"]["outputs"] == {"return_probability": "number"}
        poll(tools, lambda names: "predict_return_risk" in names, 120, "catalog model discovery")
        prediction = api(function_url, "/api/predict", catalog_token, "POST", {
            "workspace_id": workspace, "actor": actor, "correlation_id": str(uuid4()),
            "model_id": model["model_id"], "model_version": version,
            "rows": [{"category": "Electronics", "region": "South", "order_amount": 650}],
        })
        assert 0 <= prediction["predictions"][0]["return_probability"] <= 1
        args = {"dataset": "curated.orders_nov", "model_version": version, "regions": ["South"]}
        drift = job("drift", args)
        assert drift["drift_detected"] and drift["psi"]["order_amount"] >= 0.25
        batch = job("batch_score", args)
        assert batch["row_count"] > 0 and batch["object"].startswith("copilot_outputs.return_risk_")
        assert job("rescore", args)["row_count"] == batch["row_count"]
        retrained = job("retrain", {"dataset": "curated.model_training"})
        assert retrained["model_version"] != version and retrained["metrics"]["holdout_rows"] > 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--outputs", type=Path, default=Path("infra/.outputs.json"))
    parser.add_argument("--backend-url")
    parser.add_argument("--exercise-synthetic-workflows", action="store_true")
    parser.add_argument("--verify-read-policies", action="store_true")
    args = parser.parse_args()
    if not (args.exercise_synthetic_workflows or args.verify_read_policies):
        parser.error("Choose at least one verification mode")
    try:
        cfg = outputs(args.outputs)
        path = cfg["workspaceId"].split("/")
        if len(path) != 9 or path[1] != "subscriptions" or path[7] != "workspaces":
            raise ValueError
        subscription = str(UUID(path[2]))
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        parser.error("Supply readable ARM outputs with the authorized Synapse workspace resource ID")

    regional_profiles = ("SYNAPSEIQ_SQL_SOUTH_AZ_CONFIG", "SYNAPSEIQ_SQL_NORTH_AZ_CONFIG")
    if args.verify_read_policies:
        missing = [name for name in regional_profiles if not os.getenv(name) or not Path(os.environ[name]).is_dir()]
        if missing:
            parser.error("Signed-in Azure CLI profile directories required: " + ", ".join(missing))

    tokens = {}
    if args.exercise_synthetic_workflows:
        from infra.preflight import valid_https

        if not valid_https(args.backend_url):
            parser.error("--backend-url must name the authorized HTTPS backend")
        for name in ("SYNAPSEIQ_CATALOG_TOKEN_FILE", "SYNAPSEIQ_ANALYST_TOKEN_FILE"):
            try:
                tokens[name] = Path(os.environ[name]).read_text().strip()
                if not tokens[name]:
                    raise ValueError
            except (KeyError, OSError, ValueError):
                parser.error("A readable, nonempty token file is required in " + name)

    if args.verify_read_policies:
        scoped_read(cfg, "serverless", subscription)
        if cfg["dedicatedPool"]:
            scoped_read(cfg, "dedicated", subscription)
    if args.exercise_synthetic_workflows:
        workflows(cfg, args.backend_url.rstrip("/"), AzureCliCredential(subscription=subscription),
                  tokens["SYNAPSEIQ_CATALOG_TOKEN_FILE"], tokens["SYNAPSEIQ_ANALYST_TOKEN_FILE"])


if __name__ == "__main__":
    main()
