"""Tests of the Agent 1 adapter protocol with a synthetic HTTP transport."""
import json

import httpx

from backend.adapters import Azure
from backend.auth import Grant, Principal
from mcp_server.tools import Tools


WORKSPACE = "/subscriptions/demo/resourcegroups/example/providers/microsoft.synapse/workspaces/example"
MODEL = WORKSPACE + "/models/return_risk"
RUN = "27fc3bd5-c157-4d29-adbf-14b3f05811f5"


def test_function_prediction_and_jobs_use_workspace_and_stable_identity():
    calls = []

    def dispatch(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.url.path, body))
        assert request.headers["Authorization"] == "Bearer synthetic-service-identity"
        if request.url.path == "/api/predict":
            assert body["rows"] == [{"category": "Home", "region": "South", "order_amount": 20.0}]
            assert body["model_id"] == MODEL
            return httpx.Response(200, json={"predictions": [{"return_probability": 0.7}]})
        if request.url.path == "/api/jobs":
            assert body["job_id"] == RUN and body["actor"] == "operator"
            assert body["correlation_id"] == "corr-1"
            assert body["parameters"]["regions"] == ["South"]
            return httpx.Response(202, json={"state": "queued", "source_run_id": None})
        assert request.url.path == f"/api/jobs/{RUN}"
        return httpx.Response(200, json={"state": "published", "source_run_id": RUN,
                                         "result": {"object": "copilot_outputs.return_risk_example"}})

    adapter = object.__new__(Azure)
    adapter.config = {WORKSPACE: {"function_url": "https://example.azurewebsites.net",
                                 "function_audience": "api://synthetic-audience"}}
    adapter.http = httpx.Client(transport=httpx.MockTransport(dispatch))

    def token(audience):
        assert audience == "api://synthetic-audience/.default"
        return "synthetic-service-identity"

    adapter.token = token
    grant = Grant(frozenset({"reader", "operator"}), row_scopes={"region": "South"})
    actor = Principal("operator", {WORKSPACE: grant}, user=True)
    model = {"id": MODEL, "version": RUN}
    result = adapter.score(WORKSPACE, actor, model, [{"category": "Home", "region": "South", "order_amount": 20.0}], "corr-1")
    assert result == [{"return_probability": 0.7}]
    operation = {"kind": "function", "target": "batch_score"}
    params = Tools._runtime_parameters(operation, {"regions": ["*"]}, {"id": "curated.orders"}, model, grant)
    assert adapter.submit(WORKSPACE, operation, params, RUN, "corr-1", actor.actor)["status"] == "queued"
    status = adapter.job(WORKSPACE, operation, RUN, None)
    assert status["status"] == "succeeded" and status["source_run_id"] == RUN
    assert len(calls) == 3


def test_pipeline_authoring_submits_only_the_approved_action():
    requests = []

    def record(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.url.path == "/api/pipelines"
        return httpx.Response(200, json={"state": payload["action"], "source_run_id": RUN, "pipeline": "synthetic"})

    adapter = object.__new__(Azure)
    adapter.config = {WORKSPACE: {"function_url": "https://example.azurewebsites.net",
                                 "function_audience": "api://synthetic"}}
    adapter.http = httpx.Client(transport=httpx.MockTransport(record))
    adapter.token = lambda _: "synthetic"
    result = adapter.submit(WORKSPACE, {"kind": "pipeline_author"}, {
        "template": "daily_retail_refresh", "hour_utc": 2, "minute_utc": 30, "action": "enable"
    }, RUN, "corr-1", "operator")
    assert [request["action"] for request in requests] == ["enable"]
    assert requests[0]["operation_id"] == RUN
    assert result["status"] == "succeeded"
