"""Explicit Azure data-plane provisioning after the ARM deployment."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import secrets
import subprocess
import time
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZIP_DEFLATED, ZipFile

import certifi
from azure.core.exceptions import ResourceExistsError
from azure.identity import AzureCliCredential
from azure.storage.blob import BlobServiceClient
import httpx
import pytds

from synapse.pipelines.compiler import artifacts
from synapse.retail import generate, validate_retail

ROOT = Path(__file__).resolve().parents[1]
PRINCIPAL = re.compile(r"[a-zA-Z0-9@._ +\-]{1,128}\Z")


def az(*args):
    return subprocess.run(["az", *args, "--only-show-errors"], text=True, stdout=subprocess.PIPE, check=True).stdout


def outputs(path):
    values = json.loads(path.read_text())
    return {key: value["value"] for key, value in values.items()}


def sql(host, database, credential):
    return pytds.connect(server=host, database=database, autocommit=True, timeout=120, login_timeout=15,
                         cafile=certifi.where(), validate_host=True,
                         access_token_callable=lambda: credential.get_token("https://database.windows.net/.default").token)


def execute_sql(host, database, credential, name, values, *, dedicated_views=False):
    contents = (ROOT / "synapse/sql" / name).read_text()
    tokens = set(re.findall(r"\$\((\w+)\)", contents))
    missing = tokens - values.keys()
    if missing:
        raise ValueError(f"{name} has unknown SQL deployment parameters: {', '.join(sorted(missing))}")
    rendered = re.sub(r"\$\((\w+)\)", lambda match: values[match.group(1)], contents)
    with closing(sql(host, database, credential)) as connection:
        cursor = connection.cursor()
        for batch in re.split(r"^GO\s*$", rendered, flags=re.M):
            batch = batch.strip()
            if not batch:
                continue
            if dedicated_views:
                prefix = re.match(r"CREATE OR ALTER VIEW (curated\.[a-z_]+) AS", batch)
                if prefix is None:
                    raise ValueError(f"{name} contains a statement outside the dedicated view release")
                cursor.execute("SELECT OBJECT_ID(%s, 'V')", (prefix[1],))
                verb = "ALTER" if cursor.fetchone()[0] is not None else "CREATE"
                batch = verb + batch[len("CREATE OR ALTER"):]
            cursor.execute(batch)


def sql_setup(args, config, credential):
    names = {row["purpose"]: row["name"] for row in config["identities"]}
    values = dict(South=args.south, North=args.north, Lake=config["lakeAccount"], Catalog=names["catalog"],
                  Publisher=names["publisher"], MasterKey=secrets.token_urlsafe(36) + "9!Aa")
    for name in ("South", "North", "Catalog", "Publisher"):
        if not PRINCIPAL.fullmatch(values[name]):
            raise SystemExit("Supply a supported Entra principal display name or user principal name")
    if args.south == args.north:
        raise SystemExit("Supply distinct North and South Entra principals")
    db = config["sqlDatabase"]
    if not re.fullmatch(r"[a-z0-9]{3,24}", values["Lake"]) or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", db):
        raise SystemExit("Invalid lake account or serverless SQL database name")
    with closing(sql(config["sqlHost"], "master", credential)) as connection:
        cursor = connection.cursor()
        cursor.execute("SELECT DB_ID(%s)", (db,))
        if cursor.fetchone()[0] is None:
            cursor.execute(f"CREATE DATABASE [{db}] COLLATE Latin1_General_100_BIN2_UTF8")
    for name in ("serverless.sql", "retail-facts.sql", "serverless-access.sql"):
        execute_sql(config["sqlHost"], db, credential, name, values)
    if config["dedicatedPool"]:
        host = f"{config['workspaceName']}.sql.azuresynapse.net"
        execute_sql(host, config["dedicatedPool"], credential, "dedicated.sql", values)
        execute_sql(host, config["dedicatedPool"], credential, "retail-facts.sql", values, dedicated_views=True)


def seed(config, credential):
    import csv
    import io
    import pyarrow as pa
    import pyarrow.parquet as parquet

    data = generate()
    validate_retail(data)
    storage = BlobServiceClient(f"https://{config['lakeAccount']}.blob.core.windows.net", credential)
    try:
        storage.get_blob_client("published", "order_reviews/bootstrap.csv").upload_blob(
            "00000000-0000-0000-0000-000000000000,0,Unknown,reviewed\n", overwrite=False)
    except ResourceExistsError:
        pass
    for name, rows in data.items():
        binary = io.BytesIO()
        parquet.write_table(pa.Table.from_pylist(rows), binary)
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        for ext, payload in (("parquet", binary.getvalue()), ("csv", text.getvalue().encode())):
            try:
                storage.get_blob_client("retail", f"seed/v1/{name}.{ext}").upload_blob(payload, overwrite=False)
            except ResourceExistsError:
                pass


def managed_links(args, config):
    resource = az("storage", "account", "show", "-g", args.group, "-n", config["lakeAccount"],
                  "--query", "id", "-o", "tsv").strip()
    for group in ("dfs", "blob"):
        name = f"synapseiq-lake-{group}"
        listed = json.loads(az("synapse", "managed-private-endpoints", "list",
                               "--workspace-name", config["workspaceName"], "-o", "json"))
        if not any(item["name"].split("/")[-1] == name for item in listed):
            az("synapse", "managed-private-endpoints", "create", "--workspace-name", config["workspaceName"],
               "--pe-name", name, "--file", json.dumps({"privateLinkResourceId": resource, "groupId": group}), "-o", "none")
    print("Managed private endpoint requests are present. Approve both on the lake before running Spark.")


def rbac(config):
    workspace = config["workspaceName"]
    ids = {row["purpose"]: row["principalId"] for row in config["identities"]}
    grants = [
        (ids["jobs"], "Synapse Monitoring Operator", ()),
        (ids["jobs"], "Synapse Compute Operator", ("--item", config["sparkPool"], "--item-type", "bigDataPools")),
        (ids["jobs"], "Synapse Credential User", ("--item", "WorkspaceSystemIdentity", "--item-type", "credentials")),
        (ids["author"], "Synapse Artifact Publisher", ()),
        (ids["author"], "Synapse Credential User", ("--item", "WorkspaceSystemIdentity", "--item-type", "credentials")),
    ]
    for principal, role, scope in grants:
        assignment = str(uuid5(NAMESPACE_URL, f"{workspace}/{principal}/{role}/{scope}"))
        az("synapse", "role", "assignment", "create", "--workspace-name", workspace,
           "--assignee-object-id", principal, "--assignee-principal-type", "ServicePrincipal",
           "--role", role, "--assignment-id", assignment, *scope, "-o", "none")


def publish(args, config, credential):
    if config["privateMode"] and not config["selfHostedIr"]:
        raise SystemExit("Private deployments require a registered self-hosted integration runtime for Web Activities")
    if bool(args.curator_url) != bool(args.curator_audience):
        raise SystemExit("Supply both Curator URL and Curator resource audience to deploy the nightly workflow")
    bundle = artifacts(config["workspaceId"], config["lakeAccount"], config["sparkPool"], config["notifierUrl"],
                       config["executionAudience"], config["selfHostedIr"], args.curator_url, args.curator_audience,
                       actor=config["workspacePrincipalId"])
    if args.render_to:
        args.render_to.write_text(json.dumps(bundle, indent=2) + "\n")
        return
    endpoint = f"https://{config['workspaceName']}.dev.azuresynapse.net"
    with httpx.Client(timeout=45, follow_redirects=False) as client:
        for kind, items in bundle.items():
            for name, body in items.items():
                url = f"{endpoint}/{kind}/{name}"
                headers = {"Authorization": "Bearer " + credential.get_token("https://dev.azuresynapse.net/.default").token}
                response = client.put(url, params={"api-version": "2020-12-01"}, json={"properties": body}, headers=headers)
                if response.is_error:
                    raise SystemExit(f"Synapse deploy failed for {kind}/{name}: HTTP {response.status_code}")
                for _ in range(20):
                    readback = client.get(url, params={"api-version": "2020-12-01"}, headers=headers)
                    if readback.is_success or readback.status_code not in (404, 429, 503):
                        break
                    time.sleep(3)
                if readback.is_error:
                    raise SystemExit(f"Synapse readback failed for {kind}/{name}: HTTP {readback.status_code}")
    print("Published and read back Synapse artifacts. Triggers are disabled until explicitly started.")


def deploy_function(args, config):
    with TemporaryDirectory() as directory:
        archive = Path(directory) / "function.zip"
        src = ROOT / "functions"
        with ZipFile(archive, "w", ZIP_DEFLATED) as package:
            for file in [src / name for name in ("host.json", "function_app.py", "requirements.txt")] + list((src / "synapseiq_azure").glob("*.py")):
                package.write(file, file.relative_to(src))
        az("functionapp", "deployment", "source", "config-zip", "-g", args.group,
           "-n", config["functionApp"], "--src", str(archive), "--build-remote", "true", "-o", "none")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("seed", "sql", "network", "rbac", "artifacts", "function"))
    parser.add_argument("--group")
    parser.add_argument("--outputs", type=Path, default=ROOT / "infra/.outputs.json")
    parser.add_argument("--south")
    parser.add_argument("--north")
    parser.add_argument("--curator-url")
    parser.add_argument("--curator-audience")
    parser.add_argument("--render-to", type=Path)
    args = parser.parse_args()
    cfg = outputs(args.outputs)
    if args.action in ("network", "function") and not args.group:
        parser.error("--group is required for network and function")
    if args.action == "sql" and (not args.south or not args.north):
        parser.error("--south and --north are required for SQL provisioning")
    credential = None if args.action == "artifacts" and args.render_to else AzureCliCredential()
    try:
        if args.action == "network":
            managed_links(args, cfg)
        elif args.action == "seed":
            seed(cfg, credential)
        elif args.action == "sql":
            sql_setup(args, cfg, credential)
        elif args.action == "function":
            deploy_function(args, cfg)
        elif args.action == "rbac":
            rbac(cfg)
        else:
            publish(args, cfg, credential)
    except pytds.Error as exc:
        raise SystemExit(f"SQL deployment failed ({type(exc).__name__}). Check endpoint, Entra administrator and SQL permissions.") from None


if __name__ == "__main__":
    main()
