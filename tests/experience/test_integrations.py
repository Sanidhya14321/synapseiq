import base64
import io
import json
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest

from agent.contracts import ServiceError
from integrations.powerbi import PowerBI, build_project
from integrations.servicenow import ServiceNow


def test_powerbi_project_preserves_governed_rows_and_lineage():
    rows = [{"category": "Home", "score": 0.56}, {"category": "=1+2", "score": 0.42}]
    turn = {"status": "success", "workspace_id": "retail", "question_id": "project-fixture",
            "correlation_id": "project-source", "result": {"rows": rows, "dataset_ids": ["returns"],
            "lineage": [{"dataset_id": "returns", "source_run_id": "synthetic-run"}]}}
    with ZipFile(io.BytesIO(build_project(turn))) as package:
        manifest = json.loads(package.read("SynapseIQ.pbip"))
        report = manifest["artifacts"][0]["report"]["path"]
        binding = json.loads(package.read(f"{report}/definition.pbir"))["datasetReference"]["byPath"]["path"]
        model = json.loads(package.read(binding.removeprefix("../") + "/model.bim"))
        table = model["model"]["tables"][0]
        inline_data = table["partitions"][0]["source"]["expression"][2].split('"')[1]
        assert json.loads(base64.b64decode(inline_data)) == [["Home", 0.56], ["=1+2", 0.42]]
        assert json.loads(package.read("provenance.json"))["lineage"][0]["source_run_id"] == "synthetic-run"
        assert "'=1+2" in package.read("result.csv").decode()
        assert len([name for name in package.namelist() if name.endswith("/visual.json")]) == 1


@pytest.mark.asyncio
async def test_powerbi_timeout_reconciles_and_never_posts_twice():
    source, report, target, model, req = [str(uuid4()) for _ in range(5)]
    requests = []
    attempts = 0

    async def transport(request):
        requests.append(request.method)
        if request.method == "POST":
            data = json.loads(request.content)
            assert data["targetModelId"] == model
            raise httpx.ReadTimeout("unknown outcome")
        data = [{"id": report, "name": f"Report [{req}]", "datasetId": model}] if requests.count("GET") > 2 else []
        return httpx.Response(200, json={"value": data})

    async def token():
        return "synthetic-transport-token"

    async def reserve():
        nonlocal attempts
        attempts += 1
        return attempts == 1

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        adapter = PowerBI(http, token, {"retail": {"returns": {
            "source_workspace": source, "report": report, "target_workspace": target, "model": model}}})
        first = await adapter.publish("retail", "returns", req, "Report", reserve=reserve)
        second = await adapter.publish("retail", "returns", req, "Report", reserve=reserve)
        third = await adapter.publish("retail", "returns", req, "Report", reserve=reserve)
    assert [first["status"], second["status"], third["status"]] == ["unconfirmed", "unconfirmed", "published"]
    assert requests.count("POST") == 1


@pytest.mark.asyncio
async def test_servicenow_checks_authoritative_review_and_actor():
    sys_id = uuid4().hex
    approver = str(uuid4())

    async def transport(request):
        assert request.url.path == f"/api/now/table/sysapproval_approver/{sys_id}"
        return httpx.Response(200, json={"result": {"sys_id": sys_id,
            "u_workspace_id": "retail", "u_approval_id": "approval-fixture", "u_approver_oid": approver,
            "u_correlation_id": "correlation-fixture", "state": "rejected"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        adapter = ServiceNow(http, "https://fixture.service-now.com", "synthetic-token", "sysapproval_approver")
        assert await adapter.decision(sys_id, approver) == ("retail", "approval-fixture", False, "correlation-fixture")
        with pytest.raises(ServiceError, match="forbidden"):
            await adapter.decision(sys_id, str(uuid4()))


def test_staging_channel_checks_use_supplied_tokens_and_verify_replay(tmp_path):
    from types import SimpleNamespace

    from integrations.staging_check import power_bi, service_now, teams

    approver = tmp_path / "approver"
    other = tmp_path / "other"
    approver.write_text("synthetic-reviewer")
    other.write_text("synthetic-other")
    operation = uuid4()
    host = "https://staging.invalid"
    correlation = "staging-synthetic"

    def transport(request):
        path = request.url.path
        if path == "/api/teams/messages":
            return httpx.Response(401)
        if path == "/api/servicenow/decision":
            if request.headers["Authorization"] == "Bearer synthetic-other":
                return httpx.Response(403)
            return httpx.Response(200, json={"workspace_id": "retail", "status": "approved",
                                             "approval_id": "staging-approval", "correlation_id": correlation})
        assert path == f"/api/channels/powerbi/{operation}"
        return httpx.Response(200, json={"workspace_id": "retail", "status": "published",
                                         "publication_id": str(operation), "correlation_id": correlation,
                                         "report_id": "staging-report", "actor": "staging-delivery"})

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        assert teams(client, SimpleNamespace(host=host))["unauthenticated_activity"] == 401
        approved = service_now(client, SimpleNamespace(
            host=host, sys_id="test", ineligible_token_file=other, approver_token_file=approver,
            approval_id="staging-approval", correlation_id=correlation, decision="approved",
        ))
        assert approved["workspace_id"] == "retail"
        report = power_bi(client, SimpleNamespace(
            host=host, workspace="retail", title="Staging report", template="returns",
            delivery_token_file=approver, publication_id=operation, correlation_id=correlation,
        ))
        assert report["report_id"] == "staging-report"
