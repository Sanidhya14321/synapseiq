import re
from uuid import UUID

import httpx

from agent.contracts import ServiceError

ROOT = "https://api.powerbi.com/v1.0/myorg"


class PowerBI:
    """Transport for a preauthorized report template and model mapping."""

    def __init__(self, client: httpx.AsyncClient, token_provider, mappings: dict):
        self.client = client
        self.token_provider = token_provider
        self.mappings = mappings

    async def publish(self, workspace, template, publication_id, title, *, reserve=None):
        config = self.mappings.get(workspace, {}).get(template)
        if not config:
            raise ServiceError("forbidden")
        publication = str(UUID(publication_id))
        source, report, target, model = (str(UUID(config[key])) for key in
                                          ("source_workspace", "report", "target_workspace", "model"))
        title = re.sub(r"[^\w .()-]", "", title).strip()[:110] or "SynapseIQ report"
        name = f"{title} [{publication}]"
        headers = {"Authorization": f"Bearer {await self.token_provider()}"}
        try:
            listing = await self.client.get(f"{ROOT}/groups/{target}/reports", headers=headers)
            listing.raise_for_status()
            reports = listing.json()["value"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise ServiceError("powerbi_unavailable", retryable=True) from exc
        matches = [item for item in reports if item.get("name", "").endswith(f"[{publication}]")]
        if len(matches) == 1 and matches[0].get("datasetId") == model:
            return {"publication_id": publication, "status": "published", "report_id": matches[0]["id"],
                    "report_url": matches[0].get("webUrl")}
        if matches:
            raise ServiceError("powerbi_publication_conflict")
        if reserve and not await reserve():
            return {"publication_id": publication, "status": "unconfirmed"}
        try:
            copy = await self.client.post(f"{ROOT}/groups/{source}/reports/{report}/Clone", headers=headers,
                                          json={"name": name, "targetWorkspaceId": target, "targetModelId": model})
            if copy.status_code in {400, 401, 403, 404}:
                raise ServiceError("powerbi_publication_rejected")
            copy.raise_for_status()
            report = copy.json()
            return {"publication_id": publication, "status": "published", "report_id": report["id"],
                    "report_url": report.get("webUrl")}
        except (httpx.HTTPError, ValueError, KeyError):
            # Clone has no client-generated report ID. Reconcile an ambiguous response
            # by the stable marker before an operator can authorize another write.
            return {"publication_id": publication, "status": "unconfirmed"}


def build_project(turn):
    """Build a PBIP project with a PBIR table, local semantic model and lineage."""
    import base64
    import csv
    import io
    import json
    import uuid
    import zipfile

    from agent.gateway import ServiceError as GatewayError

    root = "https://developer.microsoft.com/json-schemas/fabric"
    report_root = "SynapseIQ.Report"
    model_root = "SynapseIQ.SemanticModel"
    report_schema = "item/report/definition"
    page = "b2548901677e45d18f69"
    visual = "9a782701cba54b0e9749"

    data = turn.get("result") or {}
    rows = data.get("rows")
    if turn.get("status") != "success" or not rows or any(not isinstance(row, dict) for row in rows):
        raise GatewayError(409, "report_unavailable", "This turn has no verified tabular result.")
    fields = list(dict.fromkeys(key for row in rows for key in row))[:100]
    if not fields:
        raise GatewayError(409, "report_unavailable", "The result has no report fields.")
    if len({field.casefold() for field in fields}) != len(fields):
        raise GatewayError(409, "report_unavailable", "Report field names must be case-insensitively unique.")

    def schema(path):
        return {"$schema": f"{root}/{path}/schema.json"}

    serialized = io.StringIO()
    writer = csv.DictWriter(serialized, fieldnames=fields)
    writer.writerow({key: _cell(key) for key in fields})
    writer.writerows({key: _cell(row.get(key)) for key in fields} for row in rows)

    embedded = base64.b64encode(json.dumps([[row.get(key) for key in fields] for row in rows],
                                           ensure_ascii=False, separators=(",", ":")).encode()).decode()
    names = base64.b64encode(json.dumps(fields, ensure_ascii=False).encode()).decode()
    columns = []
    for key in fields:
        values = [row[key] for row in rows if row.get(key) is not None]
        kind = "double" if values and all(type(value) in {int, float} for value in values) else "string"
        columns.append({"name": key, "sourceColumn": key, "dataType": kind, "summarizeBy": "none"})

    def platform(kind):
        key = uuid.uuid5(uuid.NAMESPACE_URL, f"synapseiq:{turn['question_id']}:{kind}")
        return {**schema("gitIntegration/platformProperties/2.0.0"),
                "metadata": {"type": kind, "displayName": "SynapseIQ"},
                "config": {"version": "2.0", "logicalId": str(key)}}

    def field_ref(name):
        return {"field": {"Column": {"Expression": {"SourceRef": {"Entity": "Results"}}, "Property": name}},
                "queryRef": f"Results.{name}", "nativeQueryRef": name}

    definition = f"{report_root}/definition"
    archive_files = {
        "SynapseIQ.pbip": {**schema("pbip/pbipProperties/1.0.0"), "version": "1.0",
                         "artifacts": [{"report": {"path": report_root}}], "settings": {"enableAutoRecovery": True}},
        f"{report_root}/.platform": platform("Report"),
        f"{report_root}/definition.pbir": {**schema("item/report/definitionProperties/2.0.0"), "version": "4.0",
                                          "datasetReference": {"byPath": {"path": f"../{model_root}"}}},
        f"{definition}/version.json": {**schema(f"{report_schema}/versionMetadata/1.0.0"), "version": "2.0.0"},
        f"{definition}/report.json": {**schema(f"{report_schema}/report/3.3.0"),
                                      "themeCollection": {}, "settings": {"exportDataMode": "None"}},
        f"{definition}/pages/pages.json": {**schema(f"{report_schema}/pagesMetadata/1.1.0"),
                                            "pageOrder": [page], "activePageName": page},
        f"{definition}/pages/{page}/page.json": {**schema(f"{report_schema}/page/2.1.0"), "name": page,
                                                 "displayName": "Governed results", "displayOption": "FitToPage",
                                                 "height": 720, "width": 1280},
        f"{definition}/pages/{page}/visuals/{visual}/visual.json": {
            **schema(f"{report_schema}/visualContainer/2.9.0"), "name": visual,
            "position": {"x": 36, "y": 36, "z": 1000, "width": 1208, "height": 648, "tabOrder": 1000},
            "visual": {"visualType": "tableEx", "query": {
                "queryState": {"Values": {"projections": [field_ref(key) for key in fields]}}
            }},
        },
        f"{model_root}/.platform": platform("SemanticModel"),
        f"{model_root}/definition.pbism": {"version": "1.0", "settings": {}},
        f"{model_root}/model.bim": {"name": "SynapseIQ", "compatibilityLevel": 1600, "model": {
            "culture": "en-US", "defaultPowerBIDataSourceVersion": "powerBI_V3",
            "tables": [{"name": "Results", "columns": columns, "partitions": [{
                "name": "Results", "mode": "import", "source": {"type": "m", "expression": [
                    "let",
                    f'    Headers = Json.Document(Binary.FromText("{names}", BinaryEncoding.Base64)),',
                    f'    Rows = Json.Document(Binary.FromText("{embedded}", BinaryEncoding.Base64)),',
                    "    Results = Table.FromRows(Rows, Headers),",
                    "    Types = List.Zip({Headers, {" +
                    ", ".join("type number" if col["dataType"] == "double" else "type text" for col in columns) + "}}),",
                    '    Typed = Table.TransformColumnTypes(Results, Types, "en-US")',
                    "in Typed",
                ]},
            }]}],
        }},
        "provenance.json": {
            "workspace_id": turn["workspace_id"], "question_id": turn["question_id"],
            "correlation_id": turn["correlation_id"], "dataset_ids": data.get("dataset_ids"),
            "sources": data.get("sources"), "lineage": data.get("lineage"), "freshness": data.get("freshness"),
        },
    }
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for filename, contents in archive_files.items():
            archive.writestr(filename, json.dumps(contents, ensure_ascii=False, indent=2))
        archive.writestr("result.csv", serialized.getvalue())
        archive.writestr("README.txt", "Unzip the project, open SynapseIQ.pbip in Power BI Desktop and Refresh.\n"
                         "This snapshot contains an authorized query result and must be shared under workspace policy.\n")
    return package.getvalue()


def _cell(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value
