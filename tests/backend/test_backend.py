"""Defensive regression tests against the public REST and MCP entry points."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import os
import socket
from threading import Thread
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
import pytest
import uvicorn
from sqlalchemy import create_engine

from backend.adapters import FIXTURES
from mcp_server.app import create_app, discovery_limits


BASE = "/v1/workspaces/retail"


def headers(actor, **extra):
    return {"Authorization": f"Bearer fixture-{actor}", **extra}


@pytest.fixture
def configured(monkeypatch, tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog.write_text((FIXTURES / "catalog.json").read_text())
    monkeypatch.setenv("SYNAPSEIQ_PROFILE", "fixture")
    monkeypatch.setenv("SYNAPSEIQ_POLL_SECONDS", "1")
    postgres = os.environ.get("SYNAPSEIQ_TEST_POSTGRES")
    if postgres:
        schema = "test_" + uuid4().hex
        engine = create_engine(postgres)
        with engine.begin() as conn:
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
        database_url = f"{postgres}?options=-csearch_path%3D{schema}"
    else:
        database_url = "sqlite:///" + str(tmp_path / "backend.sqlite")
    monkeypatch.setenv("SYNAPSEIQ_DATABASE_URL", database_url)
    monkeypatch.setenv("SYNAPSEIQ_FIXTURE_CATALOG", str(catalog))
    grants = {}
    for actor, roles in {
        "analyst": ["reader", "sql"], "south": ["reader", "sql"], "operator": ["reader", "operator"],
        "approver": ["approver"], "curator": ["curator"], "notifier": ["notifier"], "auditor": ["auditor"],
        "limited": ["reader"], "join_blind": ["reader", "sql"],
        "dev-analyst": ["reader", "sql"], "dev-south": ["reader", "sql"],
    }.items():
        grant = {"roles": roles}
        if actor in ("south", "dev-south"):
            grant["row_scopes"] = {"region": "South"}
        if actor == "limited":
            grant["datasets"] = ["curated.orders"]
            grant["models"] = []
        if actor == "join_blind":
            grant["datasets"] = ["curated.order_facts", "curated.return_facts", "curated.orders",
                                 "curated.customers", "curated.regions", "copilot_views.v_net_by_region"]
        grants[actor] = {"user": actor not in {"curator", "notifier", "auditor"}, "workspaces": {"retail": grant}}
    grants["warehouse"] = {"user": True, "workspaces": {"warehouse": {"roles": ["reader"]}}}
    monkeypatch.setenv("SYNAPSEIQ_FIXTURE_TOKENS_JSON", json.dumps({f"fixture-{actor}": actor for actor in grants}))
    monkeypatch.setenv("SYNAPSEIQ_GRANTS_JSON", json.dumps(grants))
    monkeypatch.setenv("SYNAPSEIQ_EVENT_HMAC_JSON", '{"retail":"synthetic-test-secret"}')
    yield create_app(), catalog
    if postgres:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        engine.dispose()


@pytest.fixture
def client(configured):
    app, _ = configured
    with TestClient(app) as client:
        for _ in range(40):
            if client.get("/ready").is_success:
                break
            time.sleep(0.05)
        else:
            pytest.fail("fixture catalog did not start")
        yield client


def call(client, name, args, actor="analyst", approval=None, **extra):
    return client.post(f"{BASE}/tools/{name}", json={"arguments": args, "approval_id": approval},
                       headers=headers(actor, **extra))


def event(kind="dataset.published", object_id="curated.returns_nov"):
    return {"event_type": kind, "workspace_id": "retail", "object_id": object_id,
            "event_id": str(uuid4()), "correlation_id": "notification-test", "source_run_id": "synthetic-run"}


NET = {"source": "curated.order_facts", "group_by": ["region"], "metrics": {"net_revenue": ["sum", "net_amount"]}}
GROSS = {"source": "curated.order_facts", "group_by": ["region"], "metrics": {"net_revenue": ["sum", "order_amount"]}}
VIEW = "copilot_views.v_net_by_region"


def rehearse(client, definition, proposal_id=None):
    proposal_id = proposal_id or str(uuid4())
    response = client.post(f"{BASE}/rehearsals", headers=headers("curator"), json={
        "name": VIEW, "rehearsal_id": str(uuid4()), "proposal_id": proposal_id,
        "requested_by": "analyst", "definition": definition})
    assert response.is_success, response.text
    return proposal_id, response.json()


def approve(client, proposal_id, rehearsal, definition, status="publishing", decided_by="approver", **extra):
    prior = client.get(f"{BASE}/records/proposals", params={"id": proposal_id}, headers=headers("curator")).json()["records"]
    version = {"expected_version": prior[-1]["version"]} if prior else {}
    response = client.post(f"{BASE}/records/proposals", headers=headers("curator"), json={"id": proposal_id, **version, "data": {
        "type": "view", "key": "v_net_by_region", "definition": definition, "status": status,
        "submitted_by": "analyst", "decided_by": decided_by, "rehearsal_id": rehearsal["id"], **extra}})
    assert response.is_success, response.text


def active_revision(client):
    return client.get(f"{BASE}/releases/policy", headers=headers("curator")).json()["active"][VIEW]


def publish(client, definition, release):
    return client.post("/admin/refresh", headers=headers("curator"),
                       json={**event("fixture.view_published", VIEW), "definition": definition, "release": release})


def release_view(client, definition=NET):
    proposal_id, rehearsal = rehearse(client, definition)
    assert rehearsal["status"] == "passed", rehearsal
    approve(client, proposal_id, rehearsal, definition)
    response = publish(client, definition, {"proposal_id": proposal_id, "rehearsal_id": rehearsal["id"],
                                            "expected_revision": rehearsal["base_revision"]})
    assert response.is_success, response.text
    return proposal_id, rehearsal


def tool_names(response):
    assert response.is_success, response.text
    return {tool["name"] for tool in response.json()["tools"]}


def test_typed_query_and_workspace_isolation(client):
    result = call(client, "query_orders", {"filters": [{"column": "region", "op": "eq", "value": "South"}]},
                  actor="south").json()
    assert result["untrusted_content"] and len(result["rows"]) == 6
    assert {row["region"] for row in result["rows"]} == {"South"}
    assert result["sql"].count("?") == 2
    assert call(client, "query_orders", {"limit": 1001}).status_code == 422
    assert client.get(f"{BASE}/tools", headers=headers("warehouse")).status_code == 403
    assert "query_customers" not in tool_names(client.get(f"{BASE}/tools", headers=headers("limited")))
    assert "run_readonly_sql" not in tool_names(client.get(f"{BASE}/tools", headers=headers("limited")))
    assert call(client, "run_readonly_sql", {"sql": "SELECT order_id FROM curated.orders"}, actor="south").status_code == 403


@pytest.mark.parametrize("sql", [
    "SELECT email FROM curated.customers",
    "SELECT * FROM curated.customers",
    "SELECT TOP 1001 order_id FROM curated.orders",
    "SELECT order_id FROM curated.unpublished",
    "SELECT order_id FROM unrelated.curated.orders",
    "SELECT order_id INTO archive FROM curated.orders",
    "SELECT name FROM sys.objects",
    "SELECT c.customer_id FROM curated.customers c ORDER BY c.email",
    "SELECT c.customer_id FROM curated.customers c WHERE c.email IS NULL",
])
def test_read_only_policy_rejects_unapproved_sql(client, sql):
    assert call(client, "run_readonly_sql", {"sql": sql}).status_code in {403, 422}


def test_order_by_select_alias_is_allowed_without_widening_column_access(client):
    ok = call(client, "run_readonly_sql", {"sql": "SELECT category, COUNT(order_id) AS orders FROM curated.orders "
                                                  "GROUP BY category ORDER BY orders DESC"})
    assert ok.status_code == 200, ok.text
    for sql in ("SELECT c.customer_id, c.email AS e FROM curated.customers c ORDER BY e",
                "SELECT c.customer_id AS email FROM curated.customers c ORDER BY email",
                "SELECT order_id AS n FROM curated.orders WHERE n > 1"):
        assert call(client, "run_readonly_sql", {"sql": sql}).status_code in {403, 422}, sql


def test_time_grain_buckets_dates_and_respects_row_scope(client):
    args = {"time_grain": {"column": "order_date", "grain": "month"},
            "metrics": [{"op": "sum", "column": "order_amount", "alias": "total"}]}
    analyst = call(client, "query_orders", args)
    assert analyst.status_code == 200, analyst.text
    rows = analyst.json()["rows"]
    assert [row["order_date_month"] for row in rows] == sorted({row["order_date_month"] for row in rows})
    assert all(row["order_date_month"].endswith("-01") for row in rows)
    raw = call(client, "query_orders", {"columns": ["order_date", "order_amount"], "limit": 1000}).json()["rows"]
    expected = {}
    for row in raw:
        expected[row["order_date"][:7] + "-01"] = expected.get(row["order_date"][:7] + "-01", 0) + row["order_amount"]
    assert {row["order_date_month"]: row["total"] for row in rows} == expected
    week = call(client, "query_orders", {**args, "time_grain": {"column": "order_date", "grain": "week"}}).json()["rows"]
    from datetime import date
    assert all(date.fromisoformat(row["order_date_week"]).weekday() == 0 for row in week)
    south = call(client, "query_orders", {**args, "group_by": ["region"]}, "south").json()["rows"]
    assert {row["region"] for row in south} == {"South"}
    for bad in ({"column": "region", "grain": "month"}, {"column": "order_date", "grain": "hour"}):
        assert call(client, "query_orders", {**args, "time_grain": bad}).status_code == 422
    assert call(client, "query_orders", {"time_grain": args["time_grain"]}).status_code == 422


def test_count_star_is_allowed_but_other_stars_are_not(client):
    # Regression: sqlglot 28 keeps None-valued slots on Star, which made every COUNT(*) a pii_policy refusal.
    ok = call(client, "run_readonly_sql", {"sql": "SELECT region, COUNT(*) AS n FROM curated.orders GROUP BY region"})
    assert ok.status_code == 200, ok.text
    assert sum(row["n"] for row in ok.json()["rows"]) > 0
    for sql in ("SELECT * FROM curated.orders", "SELECT COUNT(o.*) FROM curated.orders o",
                "SELECT o.* FROM curated.orders o"):
        assert call(client, "run_readonly_sql", {"sql": sql}).status_code in {403, 422}, sql


def test_rejections_carry_hints_without_revealing_restricted_columns(client):
    typo = call(client, "run_readonly_sql", {"sql": "SELECT categry FROM curated.orders"}).json()["error"]
    assert typo["code"] == "pii_policy" and "category" in typo["details"]["did_you_mean"]
    near_pii = call(client, "run_readonly_sql", {"sql": "SELECT c.emial FROM curated.customers c"}).json()["error"]
    restricted = call(client, "run_readonly_sql", {"sql": "SELECT c.email FROM curated.customers c"}).json()["error"]
    assert "email" not in near_pii["details"]["did_you_mean"]
    assert (near_pii["code"], near_pii["message"]) == (restricted["code"], restricted["message"])
    table = call(client, "run_readonly_sql", {"sql": "SELECT order_id FROM curated.order"}).json()["error"]
    assert "curated.orders" in table["details"]["did_you_mean"]


def test_approvals_replay_and_audit(client):
    args = {"table_ref": "curated.orders"}
    pending = call(client, "predict_return_risk", args, actor="operator", **{"Idempotency-Key": "same-action"}).json()
    approval = pending["error"]["details"]["approval_id"]
    assert pending["error"]["code"] == "approval_required"
    path = f"{BASE}/approvals/{approval}"
    assert client.post(path, json={"decision": "approved"}, headers=headers("operator")).status_code == 403
    for _ in range(2):
        assert client.post(path, json={"decision": "approved"}, headers=headers("approver")).status_code == 200
    assert call(client, "predict_return_risk", {"table_ref": "curated.orders_nov"}, actor="operator",
                approval=approval).json()["error"]["code"] == "approval_mismatch"
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = list(pool.map(lambda _: call(client, "predict_return_risk", args, actor="operator", approval=approval), range(5)))
    assert {response.json()["job_id"] for response in jobs} == {approval}
    status = call(client, "get_job_status", {"job_id": approval}, actor="operator").json()
    assert status["source_run_id"] == approval and status["status"] == "succeeded"
    assert call(client, "get_job_status", {"job_id": approval}, actor="analyst").status_code == 403
    rows = client.get(f"{BASE}/records/audit", headers=headers("auditor")).json()["records"]
    assert sum(row["data"]["action"] == "approved_execution" for row in rows) == 1
    assert any(row["data"].get("approver") == "approver" and row["data"].get("source_run_id") == approval for row in rows)


def test_curator_consent_and_record_scoping(client):
    route = f"{BASE}/records"
    for identifier, opted in [("private", False), ("shared", True)]:
        assert client.post(f"{route}/questions", headers=headers("analyst"), json={
            "id": identifier, "data": {"question": "Count orders for person@example.invalid", "status": "success",
                                       "curator_opt_in": opted, "sql": "sensitive statement"}
        }).status_code == 200
    own = client.get(f"{route}/questions", headers=headers("analyst")).json()["records"]
    assert len(own) == 2 and "question" not in own[0]["data"] and "sql" not in own[1]["data"]
    shared = client.get(f"{route}/questions", headers=headers("curator")).json()["records"]
    assert len(shared) == 1 and "[redacted]" in shared[0]["data"]["question"]
    assert client.get(f"{route}/questions", headers=headers("south")).json()["records"] == []
    assert client.post(f"{route}/feedback", headers=headers("south"), json={
        "id": "feedback", "data": {"question_id": "shared", "rating": 1}
    }).status_code == 404


def test_authenticated_refresh_removal_and_schema_change(client, configured):
    _, file = configured
    assert "query_returns_nov" not in tool_names(client.get(f"{BASE}/tools", headers=headers("analyst")))
    payload = event()
    assert client.post("/admin/refresh", json=payload).status_code == 401
    for replay in (False, True):
        reply = client.post("/admin/refresh", json=payload, headers=headers("notifier"))
        assert reply.is_success and reply.json()["duplicate"] is replay
    assert "query_returns_nov" in tool_names(client.get(f"{BASE}/tools", headers=headers("analyst")))
    result = call(client, "describe_returns_nov", {}).json()
    assert result["sources"][0]["source_run_id"] == "synthetic-run"
    raw = json.dumps(event("dataset.removed")).encode()
    stamp = str(int(time.time()))
    mac = hmac.digest(b"synthetic-test-secret", stamp.encode() + b"." + raw, hashlib.sha256).hex()
    reply = client.post("/admin/refresh", content=raw, headers={
        "X-SynapseIQ-Timestamp": stamp, "X-SynapseIQ-Signature": mac
    })
    assert reply.is_success, reply.text
    assert "query_returns_nov" not in tool_names(client.get(f"{BASE}/tools", headers=headers("analyst")))
    catalog = json.loads(file.read_text())
    catalog["retail"]["datasets"].append({"schema": "curated", "name": "new_sample",
                                          "columns": [{"name": "value", "type": "integer"}], "rows": [[2]]})
    catalog["retail"]["models"].append({"id": "new_model", "name": "new_model", "version": "1",
                                       "features": {"order_amount": "number"}, "score_columns": ["score"]})
    file.write_text(json.dumps(catalog))
    for _ in range(40):
        names = tool_names(client.get(f"{BASE}/tools", headers=headers("analyst")))
        if {"query_new_sample", "predict_new_model"} <= names:
            break
        time.sleep(0.06)
    else:
        pytest.fail("poll failed to publish new tools")
    sample = catalog["retail"]["datasets"][-1]
    sample["columns"][0]["name"] = "new_field"
    file.write_text(json.dumps(catalog))
    assert client.post("/admin/refresh", json=event(object_id="curated.new_sample"),
                       headers=headers("notifier")).is_success
    assert call(client, "query_new_sample", {"columns": ["value"]}).status_code == 422
    assert call(client, "query_new_sample", {"columns": ["new_field"]}).json()["rows"] == [{"new_field": 2}]


def test_fixture_curator_view_is_queryable(client):
    direct = client.post("/admin/refresh", headers=headers("curator"),
                         json={**event("fixture.view_published", VIEW), "definition": NET})
    assert direct.status_code == 403 and direct.json()["error"]["code"] == "release_required"
    release_view(client)
    data = call(client, "query_v_net_by_region", {}, actor="south").json()
    assert [row["region"] for row in data["rows"]] == ["South"]
    removed = client.post("/admin/refresh", json=event("fixture.view_removed", VIEW), headers=headers("curator"))
    assert removed.status_code == 403 and removed.json()["error"]["code"] == "release_required"
    assert call(client, "query_v_net_by_region", {}).is_success


def test_protected_release_rehearses_blocks_gross_and_enforces_binding(client):
    bad_id, bad = rehearse(client, GROSS)
    assert bad["status"] == "failed" and bad["passed_cases"] < bad["total_cases"]
    assert bad["blocked_reason"].startswith("R03: North is 40.00 higher than net revenue")
    r03 = next(case for case in bad["cases"] if case["case_id"] == "R03")
    assert r03["reason"] == "gross_not_net" and r03["observed_cents"] == {"North": 14250, "South": 9715}
    assert all(t["server"] == "synapseiq_governed" for case in bad["cases"] for t in case["trace"])
    assert {t["generated_tool"] for t in r03["trace"]} == {"discover", "call"}
    approve(client, bad_id, bad, GROSS)
    refused = publish(client, GROSS, {"proposal_id": bad_id, "rehearsal_id": bad["id"],
                                      "expected_revision": bad["base_revision"]})
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "rehearsal_required"
    assert active_revision(client).startswith("absent")

    good_id, good = rehearse(client, NET)
    assert good["status"] == "passed" and good["passed_cases"] == good["total_cases"] == 11
    by_case = {case["case_id"]: case for case in good["cases"]}
    assert by_case["R03"]["observed_cents"] == {"North": 10250, "South": 8700}
    assert by_case["R04"]["observed_cents"] == {"South": 8700} and by_case["R07"]["observed_cents"] == {}
    assert good["generator"]["server"] == "synapseiq_governed" and len(good["policy_fingerprint"]) == 64
    # Self-approval is refused server-side even with a passed rehearsal.
    approve(client, good_id, good, NET, decided_by="analyst")
    binding = {"proposal_id": good_id, "rehearsal_id": good["id"], "expected_revision": good["base_revision"]}
    assert publish(client, NET, binding).json()["error"]["code"] == "release_required"
    approve(client, good_id, good, NET)
    edited = {**NET, "metrics": {"net_revenue": ["sum", "order_amount"]}}
    assert publish(client, edited, binding).json()["error"]["code"] == "rehearsal_stale"
    assert publish(client, NET, {**binding, "expected_revision": "v9:stale"}).json()["error"]["code"] == "revision_conflict"
    assert publish(client, NET, binding).is_success
    active = active_revision(client)
    assert active.startswith("v") and active != good["base_revision"]
    # Replaying the same approval after activation is a CAS conflict, not a second release.
    assert publish(client, NET, binding).status_code == 409
    served = call(client, "query_v_net_by_region", {}, actor="analyst").json()
    assert served["release"] == {"artifact": VIEW, "revision": active, "proposal_id": good_id, "rehearsal_id": good["id"]}
    rows = served["rows"]
    assert {row["region"]: round(row["net_revenue"] * 100) for row in rows} == {"South": 55500, "North": 43000, "West": 46000}

    # Rollback restores the recorded prior revision (absent) only for the active release.
    approve(client, good_id, good, NET, status="rolling_back", published_revision_fingerprint=active,
            previous_definition=None)
    rollback = client.post("/admin/refresh", headers=headers("curator"), json={
        **event("fixture.view_removed", VIEW), "release": {"proposal_id": good_id, "kind": "rollback",
                                                           "expected_revision": active}})
    assert rollback.is_success, rollback.text
    assert call(client, "query_v_net_by_region", {}).status_code == 403
    assert client.get(f"{BASE}/rehearsals/{good['id']}", headers=headers("analyst")).status_code == 403


def test_mcp_discovery_execution_and_push(configured):
    app, _ = configured
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()

    async def scenario():
        target = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(headers=headers("analyst", **{"X-Workspace-ID": "retail"})) as wire:
            for _ in range(100):
                try:
                    if (await wire.get(target + "/ready")).is_success:
                        break
                except httpx.ConnectError:
                    pass
                await asyncio.sleep(0.03)
            changed = asyncio.Event()

            async def receive(message):
                if isinstance(message, types.ServerNotification) and isinstance(
                    message.root, types.ToolListChangedNotification
                ):
                    changed.set()

            async with streamable_http_client(target + "/mcp", http_client=wire) as (read, write, get_session):
                async with ClientSession(read, write, message_handler=receive) as session:
                    capabilities = (await session.initialize()).capabilities
                    assert capabilities.tools.listChanged
                    available = {tool.name: tool for tool in (await session.list_tools()).tools}
                    assert "query_orders" in available and "query_returns_nov" not in available
                    assert available["query_order_facts"].meta["row_grain"] == "order"
                    assert available["query_return_facts"].meta["row_grain"] == "return_event"
                    assert set(available["query_return_facts"].meta["source_dataset_ids"]) == {
                        "curated.orders", "curated.returns", "curated.customers", "curated.regions",
                    }
                    result = await session.call_tool("query_orders", {"limit": 2})
                    assert not result.isError and len(result.structuredContent["rows"]) == 2
                    assert (await wire.get(target + "/mcp", headers=headers(
                        "south", **{"X-Workspace-ID": "retail", "Mcp-Session-Id": get_session()}
                    ))).status_code == 404
                    assert (await wire.post(target + "/admin/refresh", json=event(), headers=headers("notifier"))).is_success
                    await asyncio.wait_for(changed.wait(), timeout=4)
                    assert "query_returns_nov" in {tool.name for tool in (await session.list_tools()).tools}

    try:
        asyncio.run(scenario())
    finally:
        server.should_exit = True
        thread.join(timeout=8)


def test_oversized_chunked_request_and_verified_user_role(client):
    data = (b"x" * 100_000 for _ in range(3))
    response = client.post("/admin/refresh", content=data)
    assert response.status_code == 413
    assert client.get("/v1/workspaces", headers=headers("curator")).json()["user"] is False
    assert client.get("/v1/workspaces", headers=headers("approver")).json()["user"] is True


def test_declined_approval_and_scoped_job_reads(client):
    request = {"table_ref": "curated.orders"}
    pending = call(client, "check_drift_return_risk", request, "operator").json()
    approval = pending["error"]["details"]["approval_id"]
    endpoint = f"{BASE}/approvals/{approval}"
    assert client.get(endpoint, headers=headers("analyst")).status_code == 404
    assert client.post(endpoint, headers=headers("approver"), json={"decision": "declined"}).is_success
    response = call(client, "check_drift_return_risk", request, "operator", approval=approval)
    assert response.json()["error"]["code"] == "approval_declined"
    assert client.get(f"{BASE}/records/jobs", headers=headers("operator")).json()["records"] == []


def test_typed_rate_cast_and_metric_order(client):
    result = call(client, "query_order_facts", {"group_by": ["region"],
                                              "metrics": [{"op": "avg", "column": "returned_flag", "alias": "rate"}],
                                              "order_by": [{"column": "rate", "direction": "desc"}]}).json()
    assert "AVG(CAST([returned_flag] AS FLOAT))" in result["sql"]
    assert result["rows"][0]["rate"] == pytest.approx(4 / 6)
    assert result["rows"][0]["region"] == "South"


def test_fixture_drift_status_exposes_synthetic_metrics(client):
    args = {"table_ref": "curated.orders"}
    correlation = "fixture-drift"
    pending = call(client, "check_drift_return_risk", args, "operator",
                   **{"X-Correlation-ID": correlation}).json()
    approval = pending["error"]["details"]["approval_id"]
    approved = client.post(f"{BASE}/approvals/{approval}", headers=headers("approver"),
                           json={"decision": "approved"}).json()
    assert approved["correlation_id"] == correlation
    assert call(client, "check_drift_return_risk", args, "operator", approval=approval).is_success
    job = call(client, "get_job_status", {"job_id": approval}, "operator").json()
    assert job["result"]["drift_detected"] is True
    assert job["result"]["psi"]["category"] > job["result"]["threshold"]


@pytest.mark.parametrize(("tool", "operation", "params"), [
    ("write_back", "write_back", {"order_id": 101, "region": "South", "decision": "reviewed"}),
    ("author_pipeline", "author_pipeline", {"template": "daily_retail_refresh", "hour_utc": 2,
                                           "minute_utc": 30, "action": "publish"}),
    ("run_pipeline", "ingest_returns", {}),
])
def test_roadmap_operations_have_governed_fixture_contracts(client, tool, operation, params):
    args = {"operation": operation, "parameters": params}
    reply = call(client, tool, args, "operator")
    assert reply.status_code == 409, reply.text
    approval = reply.json()["error"]["details"]["approval_id"]
    assert client.post(f"{BASE}/approvals/{approval}", headers=headers("approver"),
                       json={"decision": "approved"}).is_success
    executed = call(client, tool, args, "operator", approval=approval)
    assert executed.is_success and executed.json()["job_id"] == approval
    status = call(client, "get_job_status", {"job_id": approval}, "operator").json()
    assert status["status"] == "succeeded" and status["operation"] == operation


def test_curator_record_preserves_timestamp_and_redacts_contact_details(client):
    route = f"{BASE}/records/proposals"
    published_at = "2026-11-28T17:27:42.123456+00:00"
    data = {
        "type": "description",
        "status": "published",
        "definition": {"object_name": "curated.order_facts", "description": "Contact person@example.invalid"},
        "cluster_summary": "Contact +1 (212) 555-1234",
        "published_at": published_at,
    }
    response = client.post(route, headers=headers("curator"), json={"id": "timestamp-test", "data": data})
    assert response.is_success, response.text
    stored = client.get(route, params={"id": "timestamp-test"}, headers=headers("curator")).json()["records"][0]["data"]
    assert stored["published_at"] == published_at
    assert stored["definition"]["description"] == "Contact [redacted]"
    assert stored["cluster_summary"] == "Contact [redacted]"



@pytest.mark.parametrize(("profile", "roles", "expected"), [
    ("fixture", {"reader", "evaluator"}, (4000, 2000)),
    ("azure", {"reader", "evaluator"}, (1000, 500)),
    ("fixture", {"reader"}, (120, 60)),
    ("azure", {"reader"}, (120, 60)),
])
def test_discovery_quota_only_raises_for_fixture_evaluator(profile, roles, expected):
    assert discovery_limits(profile, roles) == expected


def test_curator_record_correlation_and_retry_ids_round_trip(client):
    retry_id = "56730574-09bd-5663-b493-036235846809"
    proposal_id = "841f109b-6e86-53c6-8864-182376849002"
    evaluation_id = "88d6661d-085c-53e8-a341-182376849002"
    request_headers = headers("curator", **{"X-Correlation-ID": retry_id})
    proposal = {"type": "view", "status": "approved", "definition": {"source": "curated.order_facts"},
                "decision_id": retry_id, "decision_operation": retry_id, "published_revision": retry_id,
                "cluster_summary": "Call 212-555-1234 for questions."}

    def save(kind, key, data):
        url = f"{BASE}/records/{kind}"
        response = client.post(url, json={"id": key, "data": data}, headers=request_headers)
        assert response.is_success, response.text
        stored = client.get(url, params={"id": key}, headers=request_headers).json()["records"][0]
        assert stored == response.json()
        return stored["data"]

    saved = save("proposals", proposal_id, proposal)
    assert saved["decision_id"] == saved["decision_operation"] == saved["published_revision"] == retry_id
    assert "212-555-1234" not in saved["cluster_summary"]
    evaluation = {"evaluation_id": evaluation_id, "proposal_id": proposal_id,
                  "source_run_id": saved["decision_operation"], "total": 1, "correct": 1, "accuracy": 1.0,
                  "cases": [{"case_id": "gold-09", "question_id": retry_id, "correlation_id": retry_id}]}
    assert save("evaluations", evaluation_id, evaluation) == evaluation
    queue = {"status": "busy", "operation": retry_id,
             "submission": {"kind": "decision", "actor": "analyst", "proposal_id": proposal_id,
                            "decision_id": retry_id, "correlation_id": retry_id, "workspace_id": "retail"}}
    assert save("automations", retry_id, queue) == queue
    assert save("automations", retry_id, queue) == queue



def test_retail_facts_preserve_grain_with_multiple_returns(client, configured):
    _, path = configured
    raw = json.loads(path.read_text())
    retail = {data["name"]: data for data in raw["retail"]["datasets"]}
    retail["returns"]["rows"].extend([
        [299, 101, "2026-10-13", "Damage", 25.0, "South"],
        [300, 101, "2026-10-14", "Damage", 900.0, "North"],
    ])
    replacement = path.with_suffix(".next")
    replacement.write_text(json.dumps(raw))
    replacement.replace(path)

    def aggregate(dataset, metrics, actor="analyst"):
        r = call(client, f"query_{dataset}", {"metrics": metrics}, actor=actor)
        assert r.is_success, r.text
        return r.json()["rows"][0]

    metrics = [{"op": op, "column": col, "alias": alias} for op, col, alias in [
        ("count", "order_id", "orders"), ("sum", "return_count", "events"),
        ("sum", "returned_flag", "orders_returned"), ("sum", "order_amount", "gross"),
        ("sum", "refund_amount", "refunds"), ("sum", "net_amount", "net"),
    ]]
    # Independently computed from the seed and the valid extra $25 return.
    expected = {"orders": 12, "events": 6, "orders_returned": 5, "gross": 1955.0, "refunds": 535.0, "net": 1420.0}
    assert aggregate("order_facts", metrics) == expected
    assert aggregate("order_facts", metrics, "south") == {
        "orders": 6, "events": 5, "orders_returned": 4, "gross": 945.0, "refunds": 415.0, "net": 530.0,
    }
    by_reason = call(client, "query_return_facts", {
        "columns": ["order_id", "return_id", "region"],
        "filters": [{"column": "reason", "op": "eq", "value": "Damage"}],
        "order_by": [{"column": "return_id"}],
    }, actor="south")
    assert by_reason.is_success, by_reason.text
    assert by_reason.json()["rows"] == [
        {"order_id": 101, "return_id": 201, "region": "South"},
        {"order_id": 109, "return_id": 204, "region": "South"},
        {"order_id": 101, "return_id": 299, "region": "South"},
    ]
    assert aggregate("return_facts", [{"op": "count", "column": "return_id", "alias": "events"}]) == {"events": 6}


def test_retail_facts_require_source_access_and_inherit_pii(client):
    tools = client.get(f"{BASE}/tools", headers=headers("join_blind"))
    assert tool_names(tools).isdisjoint({"query_order_facts", "query_return_facts"})
    assert call(client, "query_orders", {"limit": 1}, "join_blind").is_success
    assert call(client, "query_return_facts", {}, "join_blind").status_code == 403
    assert call(client, "run_readonly_sql", {"sql": "SELECT order_id FROM curated.order_facts"},
                "join_blind").status_code == 403
    assert call(client, "query_return_facts", {"columns": ["email"]}).status_code == 422
    assert call(client, "query_return_facts", {"columns": ["order_amount"]}).status_code == 422
    fields = {"dataset_id": "curated.customers", "column": "segment", "description": "Restricted", "pii": True}
    r = client.post(f"{BASE}/records/semantic", headers=headers("curator"),
                    json={"id": "segment-classification", "data": fields})
    assert r.is_success, r.text
    assert call(client, "query_order_facts", {"columns": ["segment"]}).status_code == 422
    assert call(client, "query_return_facts", {"filters": [{
        "column": "segment", "op": "eq", "value": "Business",
    }]}).status_code == 422
    assert call(client, "run_readonly_sql", {"sql": "SELECT segment FROM curated.return_facts"}).status_code == 403
    response = call(client, "query_order_facts", {
        "group_by": ["country"], "metrics": [{"op": "count", "column": "order_id", "alias": "orders"}],
    }, "south")
    assert response.is_success, response.text
    assert response.json()["rows"] == [{"country": "India", "orders": 6}]
    assert set(response.json()["dataset_ids"]) == {
        "curated.order_facts", "curated.orders", "curated.customers", "curated.returns", "curated.regions",
    }
    fields["column"] = "customer_id"
    key = client.post(f"{BASE}/records/semantic", headers=headers("curator"),
                      json={"id": "key-classification", "data": fields})
    assert key.is_success, key.text
    assert tool_names(client.get(f"{BASE}/tools", headers=headers("analyst"))).isdisjoint(
        {"query_order_facts", "query_return_facts"}
    )


def test_reviewed_view_discovery_exposes_only_approved_output_aliases(client):
    release_view(client)
    tools = client.get(f"{BASE}/tools", headers=headers("south")).json()["tools"]
    named = {tool["name"]: tool for tool in tools}
    assert named["query_order_facts"]["row_grain"] == "order"
    assert named["query_return_facts"]["row_grain"] == "return_event"
    assert named["query_v_net_by_region"]["reviewed_view"] == {
        "source": "curated.order_facts", "group_by": ["region"], "metrics": ["net_revenue"],
    }
    assert "query_v_net_by_region" not in tool_names(client.get(f"{BASE}/tools", headers=headers("join_blind")))
    assert call(client, "query_v_net_by_region", {}, "join_blind").status_code == 403
    feed = client.get(f"{BASE}/events", headers=headers("join_blind")).json()["events"]
    assert all(change["object_id"] != "copilot_views.v_net_by_region" for row in feed for change in row["changes"])
    classified = client.post(f"{BASE}/records/semantic", headers=headers("curator"), json={
        "id": "refund-classification", "data": {
            "dataset_id": "curated.returns", "column": "refund_amount", "description": "Restricted", "pii": True,
        },
    })
    assert classified.is_success, classified.text
    assert call(client, "query_v_net_by_region", {"columns": ["net_revenue"]}, "south").status_code == 422


def test_curator_snapshot_preserves_nested_evidence_ids_for_proposal_write(client):
    evidence_id = "56730574-09bd-5663-b493-036235846809"
    source_headers = headers("curator")

    def save(kind, key, data, expected_version=None):
        body = {"id": key, "data": data}
        if expected_version is not None:
            body["expected_version"] = expected_version
        response = client.post(f"{BASE}/records/{kind}", headers=source_headers, json=body)
        assert response.is_success, response.text
        return response.json()

    snapshot = save("automations", "frozen-curator-run", {
        "status": "running", "observations": [{
            "id": evidence_id, "terms": ["net", "revenue", "person@example.invalid"],
            "sources": ["curated.order_facts"], "dataset_ids": ["curated.order_facts"],
        }],
    })
    observation = snapshot["data"]["observations"][0]
    assert observation["id"] == evidence_id
    assert observation["terms"] == ["net", "revenue", "[redacted]"]
    draft = {"type": "view", "definition": {"source": "curated.order_facts"},
             "evidence_ids": [observation["id"]], "dataset_ids": observation["dataset_ids"],
             "cluster_summary": "Reach the analyst at 212-555-1234."}
    drafts = save("automations", snapshot["id"], {
        "status": "running", "candidates": [draft],
    }, snapshot["version"])
    persisted = client.get(f"{BASE}/records/automations", headers=source_headers,
                           params={"id": drafts["id"]}).json()["records"][0]
    saved = save("proposals", "from-frozen-evidence", {
        **persisted["data"]["candidates"][0], "status": "pending",
    })
    assert saved["data"]["evidence_ids"] == [evidence_id]
    assert saved["data"]["dataset_ids"] == ["curated.order_facts"]
    assert "212-555-1234" not in saved["data"]["cluster_summary"]


def test_typed_distinct_return_orders_and_nulls_follow_region_scope(client, configured):
    _, path = configured
    raw = json.loads(path.read_text())
    returns = next(item for item in raw["retail"]["datasets"] if item["name"] == "returns")
    returns["rows"].extend([
        [299, 101, "2026-10-13", "Damage", 25.0, "South"],
        [300, 101, "2026-10-14", "Damage", 900.0, "North"],
        [301, 101, "2026-10-15", None, 5.0, "South"],
    ])
    replacement = path.with_suffix(".next")
    replacement.write_text(json.dumps(raw))
    replacement.replace(path)

    args = {
        "group_by": ["region"],
        "metrics": [
            {"op": "count_distinct", "column": "order_id", "alias": "returned_orders"},
            {"op": "count_distinct", "column": "reason"},
            {"op": "count", "column": "return_id", "alias": "return_events"},
        ],
        "order_by": [{"column": "returned_orders", "direction": "desc"}],
    }
    # South order 101 now has three return rows, all from the South join.
    south = {"region": "South", "returned_orders": 4, "count_distinct_reason": 2, "return_events": 6}
    north = {"region": "North", "returned_orders": 1, "count_distinct_reason": 1, "return_events": 1}
    full = call(client, "query_return_facts", args)
    assert full.is_success, full.text
    assert full.json()["rows"] == [south, north]
    scoped = call(client, "query_return_facts", args, "south")
    assert scoped.is_success, scoped.text
    assert scoped.json()["rows"] == [south]
    assert "COUNT_BIG(DISTINCT [order_id])" in scoped.json()["sql"]
    assert "[region] = ?" in scoped.json()["sql"]
    nulls = call(client, "query_return_facts", {
        "filters": [{"column": "reason", "op": "is_null"}],
        "metrics": [{"op": "count_distinct", "column": "reason"}],
    }, "south")
    assert nulls.json()["rows"] == [{"count_distinct_reason": 0}]


def test_typed_distinct_requires_readable_single_column_and_unique_aliases(client):
    def count(column, alias=None):
        return {"op": "count_distinct", "column": column, **({"alias": alias} if alias else {})}

    assert call(client, "query_orders", {"metrics": [count("customer_id")]}, "south").json()["rows"] == [
        {"count_distinct_customer_id": 2},
    ]
    assert call(client, "query_order_facts", {"metrics": [count("customer_id")]}).status_code == 422
    assert call(client, "query_customers", {"metrics": [count("email")]}).status_code == 422
    assert call(client, "query_orders", {"metrics": [{"op": "count_distinct"}]}).status_code == 422
    assert call(client, "query_orders", {"metrics": [count("*")]}).status_code == 422
    assert call(client, "query_orders", {"group_by": ["region"], "metrics": [count("customer_id", "Region")]}).status_code == 422
    assert call(client, "query_orders", {"metrics": [count("order_id", "Orders"), count("customer_id", "orders")]}).status_code == 422
    assert call(client, "query_orders", {"metrics": [count("customer_id")] * 9}).status_code == 422
    assert call(client, "query_return_facts", {"metrics": [count("order_id")]}, "join_blind").status_code == 403
    classified = client.post(f"{BASE}/records/semantic", headers=headers("curator"), json={
        "id": "buyer-classification", "data": {
            "dataset_id": "curated.orders", "column": "customer_id", "description": "Restricted", "pii": True,
        },
    })
    assert classified.is_success, classified.text
    assert call(client, "query_orders", {"metrics": [count("customer_id")]}, "south").status_code == 422


def test_scrubber_never_redacts_uuids_but_still_redacts_phone_numbers():
    import uuid
    from backend.records import scrub_text
    for _ in range(2000):
        value = str(uuid.uuid4())
        assert scrub_text(value) == value
    assert scrub_text("12345678-1234-4234-8234-123456789012") == "12345678-1234-4234-8234-123456789012"
    assert "[redacted]" in scrub_text("call +1 415 555 0100") and "[redacted]" in scrub_text("415-555-0100")


def test_plan_based_scan_estimate_reported_and_ceiling_enforced(client):
    ok = call(client, "run_readonly_sql", {"sql": "SELECT region, COUNT(order_id) AS n FROM curated.orders GROUP BY region"})
    assert ok.status_code == 200, ok.text
    estimate = ok.json()["estimate"]
    assert estimate["rows_scanned"] == 12 and estimate["full_scans"] == ["curated.orders"]
    # Inequality self-joins can't use an index: 12 * 12 * 12 scanned rows exceed the fixture ceiling (1000).
    heavy = call(client, "run_readonly_sql", {"sql": "SELECT a.order_id FROM curated.orders AS a "
                                                     "JOIN curated.orders AS b ON a.order_id < b.order_id "
                                                     "JOIN curated.orders AS c ON b.order_id < c.order_id"})
    assert heavy.status_code == 422, heavy.text
    error = heavy.json()["error"]
    assert error["code"] == "scan_too_large" and error["details"]["rows_scanned"] == 1728
    assert error["details"]["max_scan_rows"] == 1000 and "filter" in error["details"]["hint"]


def test_scheduled_reports_run_as_owner_with_alerts(client):
    subs = f"{BASE}/subscriptions"
    report = {"question": "Orders by region", "tool": "query_orders", "frequency": "daily",
              "arguments": {"group_by": ["region"], "metrics": [{"op": "count", "column": "order_id", "alias": "n"}]},
              "alert": {"column": "n", "op": "gte", "threshold": 1}}
    created = {}
    for actor in ("analyst", "south"):
        response = client.post(subs, json=report, headers=headers(actor))
        assert response.status_code == 200, response.text
        created[actor] = response.json()
        assert created[actor]["last_run"]["status"] == "ok" and created[actor]["last_run"]["triggered"] is True
    # The South owner's report only ever sees South rows: row scope belongs to the owner.
    assert {row["region"] for row in created["south"]["last_run"]["preview"]} == {"South"}
    assert len({row["region"] for row in created["analyst"]["last_run"]["preview"]}) > 1
    # Owners see only their own reports.
    assert [s["id"] for s in client.get(subs, headers=headers("south")).json()["subscriptions"]] == [created["south"]["id"]]
    # Only read tools can be scheduled; users can't trigger the scheduler.
    refused = client.post(subs, json={**report, "tool": "run_readonly_sql", "arguments": {"sql": "SELECT 1"}},
                          headers=headers("limited"))
    assert refused.status_code == 403
    names = tool_names(client.get(f"{BASE}/tools", headers=headers("operator")))
    action = next(name for name in names if not name.startswith(("query_", "describe_")) and name != "run_readonly_sql")
    not_read = client.post(subs, json={**report, "tool": action, "arguments": {}}, headers=headers("operator"))
    assert not_read.status_code == 422 and not_read.json()["error"]["code"] == "subscription_requires_read"
    assert client.post(f"{subs}/run-due?force=true", headers=headers("analyst")).status_code == 403
    # The automation identity runs due reports as each owner; the alert history records the trigger.
    ran = client.post(f"{subs}/run-due?force=true", headers=headers("curator"))
    assert ran.status_code == 200, ran.text
    assert ran.json()["ran"] == 2 and ran.json()["triggered"] == 2
    south = client.get(subs, headers=headers("south")).json()["subscriptions"][0]
    assert {row["region"] for row in south["last_run"]["preview"]} == {"South"} and len(south["alerts"]) == 2
    assert client.delete(f"{subs}/{south['id']}", headers=headers("analyst")).status_code == 404
    assert client.delete(f"{subs}/{south['id']}", headers=headers("south")).status_code == 200
    assert client.get(subs, headers=headers("south")).json()["subscriptions"] == []


def test_query_results_disclose_applied_policy(client):
    arguments = {"group_by": ["region"], "metrics": [{"op": "sum", "column": "order_amount", "alias": "total"}]}
    south = call(client, "query_orders", arguments, "south").json()
    assert south["policy"]["row_scope"] == {"region": "South"}
    assert south["policy"]["row_limit"] >= len(south["rows"]) and south["policy"]["limit_reached"] is False
    analyst = call(client, "query_order_facts", {"limit": 2}, "analyst").json()
    assert analyst["policy"]["row_scope"] == {} and analyst["policy"]["limit_reached"] is True
    customers = call(client, "run_readonly_sql", {"sql": "SELECT region, COUNT(customer_id) AS n FROM curated.customers GROUP BY region"}).json()
    assert any(column.endswith(".email") for column in customers["policy"]["withheld_columns"]), customers


def test_personal_access_tokens_are_read_only_scoped_and_revocable(client):
    made = client.post("/v1/tokens", json={"name": "Claude Desktop", "days": 7}, headers=headers("operator"))
    assert made.status_code == 200, made.text
    token = made.json()["token"]
    assert token.startswith("siq_pat_") and made.json()["roles"] == ["analyst", "reader", "sql"]
    bearer = {"Authorization": f"Bearer {token}"}
    spaces = client.get("/v1/workspaces", headers=bearer).json()["workspaces"]
    assert [w["roles"] for w in spaces] == [["reader"]]  # operator dropped: tokens never run jobs or approve
    assert client.post(f"{BASE}/tools/query_orders", headers=bearer,
                       json={"arguments": {"metrics": [{"op": "count", "alias": "n"}]}}).status_code == 200
    names = lambda h: {tool["name"] for tool in client.get(f"{BASE}/tools", headers=h).json()["tools"]}
    via_token, as_operator = names(bearer), names(headers("operator"))
    assert via_token < as_operator, (via_token, as_operator)  # operator-only job tools are not offered to a token
    assert client.post("/v1/tokens", json={"name": "chain"}, headers=bearer).status_code == 403
    listed = client.get("/v1/tokens", headers=headers("operator")).json()["tokens"]
    assert listed[0]["name"] == "Claude Desktop" and "token" not in listed[0] and listed[0]["hint"] == token[-4:]
    assert client.get("/v1/tokens", headers=headers("analyst")).json()["tokens"] == []  # never another user's
    assert client.delete(f"/v1/tokens/{listed[0]['id']}", headers=headers("analyst")).status_code == 404
    assert client.delete(f"/v1/tokens/{listed[0]['id']}", headers=headers("operator")).json()["revoked"] is True
    assert client.get("/v1/workspaces", headers=bearer).status_code == 401
    south = client.post("/v1/tokens", json={"name": "south"}, headers=headers("south")).json()["token"]
    rows = client.post(f"{BASE}/tools/query_orders", headers={"Authorization": f"Bearer {south}"},
                       json={"arguments": {"group_by": ["region"], "metrics": [{"op": "count", "alias": "n"}]}}).json()["rows"]
    assert {row["region"] for row in rows} == {"South"}  # row scope follows the owner
    assert client.post("/v1/tokens", json={"name": "service"}, headers=headers("curator")).status_code == 403
    assert client.get("/v1/workspaces", headers={"Authorization": "Bearer siq_pat_forged"}).status_code == 401
