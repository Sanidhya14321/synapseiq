"""Read-only checks for the reviewed SynapseIQ deployment, with redacted output."""
import argparse
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote, urlsplit
from uuid import UUID

PROVIDERS = (
    "Microsoft.App", "Microsoft.CognitiveServices", "Microsoft.DBforPostgreSQL",
    "Microsoft.EventGrid", "Microsoft.Insights", "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity", "Microsoft.Network", "Microsoft.OperationalInsights",
    "Microsoft.Storage", "Microsoft.Synapse", "Microsoft.Web",
)
ARM_ACTIONS = (
    "Microsoft.Resources/deployments/write", "Microsoft.Authorization/roleAssignments/write",
    "Microsoft.App/managedEnvironments/write", "Microsoft.App/containerApps/write",
    "Microsoft.CognitiveServices/accounts/deployments/write",
    "Microsoft.DBforPostgreSQL/flexibleServers/write", "Microsoft.EventGrid/systemTopics/eventSubscriptions/write",
    "Microsoft.Insights/diagnosticSettings/write", "Microsoft.KeyVault/vaults/write",
    "Microsoft.ManagedIdentity/userAssignedIdentities/assign/action",
    "Microsoft.Network/privateEndpoints/write", "Microsoft.Network/privateDnsZones/write",
    "Microsoft.Storage/storageAccounts/write", "Microsoft.Synapse/workspaces/write", "Microsoft.Web/sites/write",
)
REQUIRED = (
    "prefix", "entraAdminName", "entraAdminObjectId", "workspaceSqlPassword", "postgresAdminPassword",
    "notifierAudience", "catalogAudience", "chatModel", "chatVersion", "chatDeploymentSku",
)
SECURE = {"workspaceSqlPassword", "postgresAdminPassword"}


def populated(value):
    return isinstance(value, str) and bool(value.strip())


def valid_https(value):
    if not populated(value):
        return False
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and not any((url.username, url.password, url.fragment))
    except ValueError:
        return False


def read_json(path, key):
    result = json.loads(Path(path).read_text())
    result = result[key] if key else result
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def configured(value):
    return isinstance(value, dict) and (populated(value.get("value")) or populated(value.get("secretRef")))


def app_checks(values):
    checks = []
    requirements = {
        "backend": (("SYNAPSEIQ_ENTRA_AUDIENCE",), ("SYNAPSEIQ_GRANTS_JSON",),
                    ("SYNAPSEIQ_OBO_CLIENT_ID",), ("SYNAPSEIQ_OBO_CLIENT_SECRET",),
                    ("SYNAPSEIQ_WORKSPACES_JSON", "SYNAPSEIQ_WORKSPACES_FILE")),
        "agent": (("CHAINLIT_AUTH_SECRET",), ("OAUTH_AZURE_AD_CLIENT_ID",),
                  ("OAUTH_AZURE_AD_CLIENT_SECRET",), ("OAUTH_AZURE_AD_TENANT_ID",), ("OAUTH_AZURE_AD_SCOPES",)),
        "curator": (("CURATOR_AUDIENCE",),),
    }
    for service, needs in requirements.items():
        image = "catalogImage" if service == "backend" else f"{service}Image"
        if not populated(values.get(image)):
            checks.append(image)
        params = values.get(f"{service}RuntimeSettings", [])
        secret_params = values.get(f"{service}KeyVaultSecrets", [])
        if not isinstance(params, list) or not isinstance(secret_params, list):
            checks.append(f"{service}RuntimeSettings/{service}KeyVaultSecrets shape")
            continue
        settings = {row["name"]: row for row in params if isinstance(row, dict)
                    and isinstance(row.get("name"), str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", row["name"])}
        if len(settings) != len(params):
            checks.append(f"{service} runtime setting names must be unique environment variables")
        keys = {row.get("name") for row in secret_params
                if isinstance(row, dict) and valid_https(row.get("keyVaultUrl"))}
        if service == "backend" and valid_https(values.get("catalogDatabaseSecretUri")):
            keys.add("application-database")
        for name, entry in settings.items():
            if entry.get("secretRef") and entry["secretRef"] not in keys:
                checks.append(f"{service} unresolved secretRef for {name}")
        for choices in needs:
            if not any(configured(settings.get(key)) for key in choices):
                checks.append(f"{service} {' or '.join(choices)}")
        if service == "backend":
            if not (valid_https(values.get("catalogDatabaseSecretUri"))
                    or configured(settings.get("SYNAPSEIQ_DATABASE_URL"))):
                checks.append("backend catalogDatabaseSecretUri or SYNAPSEIQ_DATABASE_URL")
            for name in ("SYNAPSEIQ_GRANTS_JSON", "SYNAPSEIQ_WORKSPACES_JSON"):
                raw = settings.get(name, {}).get("value")
                if populated(raw):
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        data = None
                    if not isinstance(data, dict) or not data:
                        checks.append(f"backend {name} requires a nonempty JSON object")
        if service == "curator" and not (populated(values.get("curatorEvaluatorStorageName"))
                                          or configured(settings.get("EVAL_TOKEN_FILE"))):
            checks.append("curator curatorEvaluatorStorageName or EVAL_TOKEN_FILE")
    return checks


def deployment_checks(parameters, require_apps):
    values = {key: entry.get("value") for key, entry in parameters.items() if isinstance(entry, dict)}
    missing = []
    for key in REQUIRED:
        definition = parameters.get(key, {})
        reference = definition.get("reference", {}) if isinstance(definition, dict) else {}
        vault = reference.get("keyVault") if isinstance(reference, dict) else None
        secret_reference = (key in SECURE and isinstance(vault, dict) and populated(vault.get("id"))
                            and populated(reference.get("secretName")))
        if not populated(values.get(key)) and not secret_reference:
            missing.append(key)
    if populated(values.get("prefix")) and not re.fullmatch(r"[a-z][a-z0-9]{2,9}", values["prefix"]):
        missing.append("prefix format")
    if populated(values.get("entraAdminObjectId")):
        try:
            UUID(values["entraAdminObjectId"])
        except ValueError:
            missing.append("entraAdminObjectId format")
    if values.get("catalogRefreshUrl") and not valid_https(values["catalogRefreshUrl"]):
        missing.append("catalogRefreshUrl HTTPS")
    if values.get("privateNetwork", True) is not False and not populated(values.get("selfHostedIrName")):
        missing.append("selfHostedIrName for privateNetwork")
    return missing, app_checks(values) if require_apps else []


def output_checks(values):
    endpoints = ("notifierUrl", "catalogUrl", "curatorUrl", "chatUrl", "openAiEndpoint", "keyVaultUri")
    names = ("workspaceId", "workspaceName", "lakeAccount", "lakeResourceId", "functionApp",
             "hostStorage", "azureLocation", "sqlHost", "sqlDatabase", "sparkPool",
             "postgresHost", "postgresDatabase", "executionAudience", "workspacePrincipalId", "notifierPrincipalId")
    issues = [name for name in names if not populated(values.get(name))]
    issues += [name for name in endpoints if not valid_https(values.get(name))]
    if type(values.get("privateMode")) is not bool or (values["privateMode"] and not populated(values.get("selfHostedIr"))):
        issues.append("privateMode/selfHostedIr")
    if populated(values.get("workspaceId")) and not values["workspaceId"].endswith(
        "/providers/microsoft.synapse/workspaces/" + str(values.get("workspaceName", "")).lower()
    ):
        issues.append("workspace identity")
    if populated(values.get("sqlHost")) and values["sqlHost"] != f"{values.get('workspaceName')}-ondemand.sql.azuresynapse.net":
        issues.append("serverless SQL endpoint")
    return issues


def az_json(*arguments):
    result = subprocess.run(["az", *arguments, "--only-show-errors", "-o", "json"],
                            capture_output=True, text=True, timeout=20, check=False)
    if result.returncode:
        raise RuntimeError("Azure CLI read failed")
    return json.loads(result.stdout)


def lacks_permissions(grants):
    def matches(action, patterns):
        return any(fnmatchcase(action.lower(), pattern.lower()) for pattern in patterns)

    return [action for action in ARM_ACTIONS if not any(
        matches(action, grant.get("actions", [])) and not matches(action, grant.get("notActions", [])) for grant in grants
    )]


def cloud_checks(subscription, group, report):
    try:
        UUID(subscription)
        if not re.fullmatch(r"[A-Za-z0-9_.()\-]{1,90}", group):
            raise ValueError
    except ValueError:
        return report("scope", ["valid --subscription UUID and --group name"])
    try:
        account = az_json("account", "show", "--subscription", subscription)
    except (RuntimeError, ValueError, subprocess.TimeoutExpired):
        return report("sign-in", ["sign in to the explicitly selected subscription"])
    report("sign-in", [] if account.get("state") == "Enabled" else ["enabled subscription"])
    for provider in PROVIDERS:
        try:
            state = az_json("provider", "show", "--subscription", subscription, "--namespace", provider,
                            "--query", "registrationState")
            report("provider", [] if state == "Registered" else [provider + " " + str(state)],
                   label=provider)
        except (RuntimeError, ValueError, subprocess.TimeoutExpired):
            report("provider-read", [f"cannot read {provider} registration"])
    try:
        az_json("group", "show", "--subscription", subscription, "--name", group, "--query", "id")
    except (RuntimeError, ValueError, subprocess.TimeoutExpired):
        return report("scope-access", ["target resource group missing or unreadable"])
    report("scope-access", [])
    base = "https://management.azure.com"
    url = f"{base}/subscriptions/{subscription}/resourcegroups/{quote(group)}/providers/Microsoft.Authorization/permissions?api-version=2022-04-01"
    grants = []
    try:
        while url:
            if not url.startswith(base + "/"):
                raise ValueError
            page = az_json("rest", "--subscription", subscription, "--method", "get", "--url", url)
            grants.extend(page["value"])
            url = page.get("nextLink")
    except (RuntimeError, KeyError, ValueError, subprocess.TimeoutExpired):
        return report("arm-permissions", ["cannot read target-scope permission summary"])
    report("arm-permissions", lacks_permissions(grants))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parameters", default=os.getenv("SYNAPSEIQ_ARM_PARAMETERS"))
    parser.add_argument("--outputs", type=Path)
    parser.add_argument("--require-apps", action="store_true", help="Check image release and app runtime settings")
    parser.add_argument("--azure", action="store_true", help="Opt in to ARM reads for a named, authorized scope")
    parser.add_argument("--subscription", default=os.getenv("AZURE_SUBSCRIPTION_ID"))
    parser.add_argument("--group", default=os.getenv("AZURE_RESOURCE_GROUP"))
    args = parser.parse_args()
    failed = False

    def report(category, issues, label=None):
        nonlocal failed
        failed |= bool(issues)
        print(f"{category}: " + ((", ".join(issues)) if issues else f"OK{f' ({label})' if label else ''}"))

    report("tooling", [] if shutil.which("az") else ["install Azure CLI"])
    try:
        parameters = read_json(args.parameters, "parameters") if args.parameters else None
    except (OSError, KeyError, ValueError):
        parameters = None
    if parameters is None:
        report("environment", ["readable ARM JSON via --parameters or SYNAPSEIQ_ARM_PARAMETERS"])
    else:
        missing, runtime = deployment_checks(parameters, args.require_apps)
        report("environment", missing)
        if args.require_apps:
            report("runtime-config", runtime)
    if args.outputs:
        try:
            values = {key: entry["value"] for key, entry in read_json(args.outputs, None).items()}
            report("deployment-outputs", output_checks(values))
        except (OSError, KeyError, TypeError, ValueError):
            report("deployment-outputs", ["readable ARM output entries with value fields"])
    if args.azure:
        if not args.subscription or not args.group:
            report("scope", ["explicit --subscription and --group required before Azure reads"])
        elif shutil.which("az"):
            cloud_checks(args.subscription, args.group, report)
    else:
        print("azure: skipped (use --azure with an explicitly authorized scope)")
    print("live checks pending: data-plane roles, VNet and private DNS, token delivery, quotas, and end-to-end probes")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
