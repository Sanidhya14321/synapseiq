from copy import deepcopy
from pathlib import Path

from infra import preflight
from infra.deploy import outputs
from infra.workspaces import manifest
from synapse.pipelines.compiler import artifacts

ROOT = Path(__file__).resolve().parents[2]
SCOPE = "30000000-0000-0000-0000-000000000001"


def parameters():
    pairs = {name: {"value": f"example-{name}"} for name in preflight.REQUIRED}
    pairs.update(prefix={"value": "synapseiq"}, entraAdminObjectId={"value": SCOPE},
                 selfHostedIrName={"value": "private-ir"})
    pairs["workspaceSqlPassword"] = {"reference": {
        "keyVault": {"id": "/synthetic/vault"}, "secretName": "workspace-password",
    }}
    return pairs


def test_local_preflight_distinguishes_settings_and_runtime():
    valid = parameters()
    assert preflight.deployment_checks(valid, False) == ([], [])
    missing, runtime = preflight.deployment_checks(valid, True)
    assert missing == []
    assert "catalogImage" in runtime
    assert "backend SYNAPSEIQ_WORKSPACES_JSON or SYNAPSEIQ_WORKSPACES_FILE" in runtime
    assert "curator curatorEvaluatorStorageName or EVAL_TOKEN_FILE" in runtime
    broken = deepcopy(valid)
    broken.pop("selfHostedIrName")
    broken["workspaceSqlPassword"]["reference"]["keyVault"] = "private-input"
    broken["catalogRefreshUrl"] = {"value": "http://example.invalid"}
    assert set(preflight.deployment_checks(broken, False)[0]) == {
        "workspaceSqlPassword", "catalogRefreshUrl HTTPS", "selfHostedIrName for privateNetwork",
    }
    broken["privateNetwork"] = {"value": False}
    assert "selfHostedIrName for privateNetwork" not in preflight.deployment_checks(broken, False)[0]


def test_cloud_preflight_only_reads_selected_scope_and_reports_provider_and_permissions(monkeypatch):
    seen, reports = [], []

    def az(*args):
        seen.append(args)
        if args[0] == "account":
            return {"state": "Enabled"}
        if args[0] == "provider":
            return "NotRegistered" if "Microsoft.Synapse" in args else "Registered"
        if args[0] == "group":
            return "/synthetic/resourceGroup"
        assert args[:2] == ("rest", "--subscription")
        assert args[3:5] == ("--method", "get")
        return {"value": [{"actions": ["*"], "notActions": ["Microsoft.Authorization/roleAssignments/*"]}]}

    monkeypatch.setattr(preflight, "az_json", az)
    preflight.cloud_checks(SCOPE, "sandbox", lambda key, issues, **_: reports.append((key, issues)))
    assert all(SCOPE in args for args in seen)
    assert ("provider", ["Microsoft.Synapse NotRegistered"]) in reports
    assert ("arm-permissions", ["Microsoft.Authorization/roleAssignments/write"]) in reports


def test_synthetic_outputs_link_manifests_and_private_artifacts():
    config = outputs(ROOT / "infra/fixtures/synthetic-outputs.json")
    assert preflight.output_checks(config) == []
    assert preflight.output_checks({**config, "selfHostedIr": ""}) == ["privateMode/selfHostedIr"]
    ws = manifest(config, 1.0, 0.02, 2.0)[config["workspaceId"]]
    assert ws["function_url"] == config["notifierUrl"] and ws["function_audience"] == config["executionAudience"]
    assert ws["sql_targets"] == [{"endpoint": config["sqlHost"], "database": config["sqlDatabase"], "kind": "serverless"}]
    assert all(ws["row_scope_columns"][f"curated.{name}"] == "region" for name in ("order_facts", "return_facts"))
    bundle = artifacts(config["workspaceId"], config["lakeAccount"], config["sparkPool"], config["notifierUrl"],
                       config["executionAudience"], config["selfHostedIr"], config["curatorUrl"], "api://synthetic")
    assert set(bundle["triggers"]) == {"tr_nightly_curator", "tr_daily_digest", "tr_daily_anomaly"}
    assert bundle["pipelines"]["pl_spark_job"]["activities"][0]["typeProperties"]["sparkPool"][
        "referenceName"] == config["sparkPool"]
    for pipeline in bundle["pipelines"].values():
        for step in pipeline["activities"]:
            if step["type"] == "WebActivity":
                properties = step["typeProperties"]
                assert properties["connectVia"]["referenceName"] == config["selfHostedIr"]
                assert properties["authentication"]["type"] == "MSI"
                if properties["url"].startswith(config["notifierUrl"]):
                    assert properties["authentication"]["resource"] == ws["function_audience"]
                else:
                    assert properties["url"].startswith(config["curatorUrl"])


def test_full_application_configuration_uses_declared_secret_refs():
    config = parameters()
    extra = {
        "catalogImage": "example.invalid/catalog:reviewed",
        "agentImage": "example.invalid/agent:reviewed",
        "curatorImage": "example.invalid/curator:reviewed",
        "catalogDatabaseSecretUri": "https://example.vault.azure.net/secrets/postgres",
        "backendKeyVaultSecrets": [{"name": "obo", "keyVaultUrl": "https://example.vault.azure.net/secrets/obo"}],
        "backendRuntimeSettings": [
            {"name": "SYNAPSEIQ_ENTRA_AUDIENCE", "value": SCOPE},
            {"name": "SYNAPSEIQ_GRANTS_JSON", "value": '{"test-actor":{"workspaces":{}}}'},
            {"name": "SYNAPSEIQ_OBO_CLIENT_ID", "value": SCOPE},
            {"name": "SYNAPSEIQ_OBO_CLIENT_SECRET", "secretRef": "obo"},
            {"name": "SYNAPSEIQ_WORKSPACES_JSON", "value": '{"synthetic":{"database":"synapseiq"}}'},
        ],
        "agentKeyVaultSecrets": [{"name": "chainlit", "keyVaultUrl": "https://example.vault.azure.net/secrets/chainlit"},
                                 {"name": "oauth", "keyVaultUrl": "https://example.vault.azure.net/secrets/oauth"}],
        "agentRuntimeSettings": [
            {"name": "CHAINLIT_AUTH_SECRET", "secretRef": "chainlit"},
            {"name": "OAUTH_AZURE_AD_CLIENT_ID", "value": SCOPE},
            {"name": "OAUTH_AZURE_AD_CLIENT_SECRET", "secretRef": "oauth"},
            {"name": "OAUTH_AZURE_AD_TENANT_ID", "value": SCOPE},
            {"name": "OAUTH_AZURE_AD_SCOPES", "value": "api://synthetic/access_as_user"},
        ],
        "curatorEvaluatorStorageName": "evaluator",
        "curatorRuntimeSettings": [{"name": "CURATOR_AUDIENCE", "value": "api://synthetic"}],
    }
    config.update({key: {"value": value} for key, value in extra.items()})
    assert preflight.deployment_checks(config, True) == ([], [])
    config["backendRuntimeSettings"]["value"][3]["secretRef"] = "undeclared"
    assert preflight.deployment_checks(config, True) == (
        [], ["backend unresolved secretRef for SYNAPSEIQ_OBO_CLIENT_SECRET"],
    )
