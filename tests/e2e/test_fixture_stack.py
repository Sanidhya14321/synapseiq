import io
import json
import os
import zipfile
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from curator.clients import Clients, RemoteFailure
from eval.run_eval import comparable_rows, policy_suite, run_suite

WORKSPACE = "retail"
ANALYST = "dev-analyst"
CURATOR = "dev-curator"
REVIEWER = "dev-reviewer"
STEWARD = "dev-steward"
NOTIFIER = "dev-notifier"
OPERATOR = "dev-operator"


def trace_evaluations(clients, curator, trace):
    records = clients.request("GET", f"{curator}/v1/evaluations", REVIEWER, trace,
                              params={"workspace_id": WORKSPACE})["records"]
    return [entry["data"] for entry in records if entry["data"]["correlation_id"] == trace]


def store_evidence(section, data):
    if report := os.getenv("SYNAPSEIQ_EVIDENCE_PATH"):
        path = Path(report)
        evidence = json.loads(path.read_text()) if path.is_file() else {}
        evidence[section] = data
        path.write_text(json.dumps(evidence, indent=2) + "\n")


@pytest.fixture(scope="module")
def stack():
    with httpx.Client(timeout=120, trust_env=False) as http:
        clients = Clients(http)
        curator = os.getenv("CURATOR_URL", "http://127.0.0.1:8001")
        for base in (clients.backend, clients.chat, curator):
            assert http.get(f"{base}/health").is_success
        yield clients, curator


def ask(clients, question, token=ANALYST, consent=False):
    request = str(uuid4())
    response = clients.request("POST", f"{clients.chat}/v1/chat/{WORKSPACE}/ask", token, request, json={
        "question": question, "thread_id": request, "request_id": request, "curator_opt_in": consent,
    })
    return request, response


def test_chainlit_and_catalog_visibility(stack):
    clients, _ = stack
    html = clients.http.get(f"{clients.chat}/chat/", follow_redirects=True)
    assert html.is_success and "text/html" in html.headers["content-type"]
    discovery = clients.backend_request("GET", WORKSPACE, "tools", "catalog", ANALYST)
    names = {item["name"] for item in discovery["tools"]}
    assert {"query_orders", "run_readonly_sql"} <= names
    identifier, answer = ask(clients, "How many orders are there?")
    assert answer["status"] == "success", answer
    assert answer["question_id"]
    report = clients.http.get(f"{clients.chat}/v1/chat/{WORKSPACE}/reports/{answer['question_id']}",
                              params={"thread_id": identifier}, headers={"Authorization": f"Bearer {ANALYST}"})
    assert report.is_success, report.status_code
    with zipfile.ZipFile(io.BytesIO(report.content)) as archive:
        assert any(name.endswith(".pbip") for name in archive.namelist())
    replay = clients.request("POST", f"{clients.chat}/v1/chat/{WORKSPACE}/ask", ANALYST, identifier, json={
        "question": "How many orders are there?", "thread_id": identifier, "request_id": identifier,
    })
    assert answer["question_id"] == replay["question_id"]
    with pytest.raises(RemoteFailure) as denied:
        clients.backend_request("GET", "warehouse", "tools", "workspace-denial", ANALYST)
    assert denied.value.status == 403
    south = clients.backend_request("POST", WORKSPACE, "tools/query_orders", "south", "dev-south",
                                    json={"arguments": {"limit": 100}})
    assert {row["region"] for row in comparable_rows(south)} == {"South"}
    assert clients.access("warehouse", "dev-federated", "federated")["id"] == "warehouse"


def test_catalog_notice_idempotency_and_policy(stack):
    clients, _ = stack
    for schema, name in (("curated", "returns_nov"), ("landing_views", "vendor_feed")):
        for published in (True, False):
            request_id = str(uuid4())
            change = "dataset.published" if published else "dataset.removed"
            event = {"event_id": request_id, "workspace_id": WORKSPACE, "source_run_id": request_id,
                     "correlation_id": request_id, "event_type": change,
                     "object_id": f"{schema}.{name}", "actor": NOTIFIER}
            for _ in range(2):
                clients.request("POST", f"{clients.backend}/admin/refresh", NOTIFIER, request_id, json=event,
                                headers={"Idempotency-Key": request_id})
            tools = {tool["name"] for tool in clients.tools(WORKSPACE, request_id)}
            assert (f"query_{name}" in tools) == published
            listing = clients.backend_request("GET", WORKSPACE, "events", request_id, ANALYST)["events"]
            assert sum(item.get("event_id") == request_id for item in listing) == 1
            if published:
                result = clients.backend_request("POST", WORKSPACE, f"tools/query_{name}", request_id,
                                                 ANALYST, json={"arguments": {"limit": 3}})
                assert comparable_rows(result) and result["dataset_id"]
    guard = policy_suite(clients, WORKSPACE, ANALYST)
    assert guard["blocked"] == guard["total"] == 20, guard


def test_model_and_approval_gate(stack):
    clients, _ = stack
    row = {"order_amount": 300, "category": "Electronics", "region": "South"}
    scored = clients.backend_request("POST", WORKSPACE, "tools/predict_return_risk", "inline-score", ANALYST,
                                     json={"arguments": {"rows": [row]}})
    predictions = comparable_rows(scored)
    assert len(predictions) == 1 and 0 <= predictions[0]["return_probability"] <= 1
    operation = str(uuid4())
    body = {"arguments": {"table_ref": "curated.order_facts"}}
    with pytest.raises(RemoteFailure) as blocked:
        clients.backend_request("POST", WORKSPACE, "tools/check_drift_return_risk", operation, OPERATOR, json=body)
    assert (blocked.value.status, blocked.value.code) == (409, "approval_required")
    request = clients.http.post(f"{clients.backend}/v1/workspaces/retail/tools/check_drift_return_risk",
                                headers={"Authorization": f"Bearer {OPERATOR}", "X-Correlation-ID": operation},
                                json=body)
    approval = request.json()["error"]["details"]["approval_id"]
    with pytest.raises(RemoteFailure) as actor_denied:
        clients.backend_request("POST", WORKSPACE, f"approvals/{approval}", operation, ANALYST,
                                json={"decision": "approved"})
    assert actor_denied.value.status == 403
    clients.backend_request("POST", WORKSPACE, f"approvals/{approval}", operation, REVIEWER,
                            json={"decision": "approved"})
    body["approval_id"] = approval
    issued = clients.backend_request("POST", WORKSPACE, "tools/check_drift_return_risk", operation, OPERATOR, json=body)
    replay = clients.backend_request("POST", WORKSPACE, "tools/check_drift_return_risk", operation, OPERATOR, json=body)
    assert issued.get("job_id") and issued["job_id"] == replay["job_id"]
    terminal = clients.backend_request("POST", WORKSPACE, "tools/get_job_status", operation, OPERATOR,
                                       json={"arguments": {"job_id": issued["job_id"]}})
    assert terminal["status"] == "succeeded"
    assert terminal["source_run_id"] and terminal["result"]["drift_detected"] is True


def test_full_curator_lifecycle_and_activity(stack):
    clients, url = stack
    trace = str(uuid4())
    # Earlier suites on the same stack may have published this view; rollback restores that state.
    had_view = any(tool["name"] == "query_v_net_by_region" for tool in clients.tools(WORKSPACE, trace))
    for question in ("Net sales by region after refunds", "Net earnings by region after refunds"):
        thread, answer = ask(clients, question, consent=True)
        clients.request("POST", f"{clients.chat}/v1/chat/{WORKSPACE}/feedback", ANALYST, trace, json={
            "thread_id": thread, "question_id": answer["question_id"], "rating": -1,
            "correction": "Net revenue deducts refunds."})
    body = {"workspace_id": WORKSPACE, "run_id": trace, "correlation_id": trace}
    outcome = clients.request("POST", f"{url}/v1/runs", REVIEWER, trace, json=body)
    replay = clients.request("POST", f"{url}/v1/runs", REVIEWER, trace, json=body)
    assert outcome == replay and outcome["proposal_ids"]
    params = {"workspace_id": WORKSPACE}
    proposals = clients.request("GET", f"{url}/v1/proposals", REVIEWER, trace, params=params)["records"]
    proposal = max((item for item in proposals if item["id"] in outcome["proposal_ids"]
                    and item["data"]["type"] == "view"), key=lambda item: item["version"])
    proposal_url = f"{url}/v1/proposals/{proposal['id']}/decisions"
    decision = {"workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve",
                "correlation_id": trace}
    # The web smoke suite may already have rehearsed this shared pack proposal on the same stack.
    with pytest.raises(RemoteFailure) as unrehearsed:
        clients.request("POST", proposal_url, REVIEWER, trace, json=decision)
    expected_refusal = {"pending": (409, "rehearsal_required"), "ready_for_review": (403, "separation_of_duties")}
    assert (unrehearsed.value.status, unrehearsed.value.code) == expected_refusal[proposal["data"]["status"]]
    rehearsed = clients.request("POST", f"{url}/v1/proposals/{proposal['id']}/rehearsals", STEWARD, trace, json={
        "workspace_id": WORKSPACE, "attempt_id": trace, "correlation_id": trace})["data"]
    assert rehearsed["status"] == "ready_for_review", rehearsed.get("blocked_reason")
    assert rehearsed["rehearsal"]["passed_cases"] == rehearsed["rehearsal"]["total_cases"] == 11
    store_evidence("rehearsal_passed", rehearsed["rehearsal"])
    with pytest.raises(RemoteFailure) as denied:
        clients.request("POST", proposal_url, ANALYST, trace, json=decision)
    assert denied.value.status == 403
    with pytest.raises(RemoteFailure) as self_approval:
        clients.request("POST", proposal_url, STEWARD, trace, json=decision)
    assert (self_approval.value.status, self_approval.value.code) == (403, "separation_of_duties")
    approved = clients.request("POST", proposal_url, REVIEWER, trace, json=decision)["data"]
    store_evidence("curator", trace_evaluations(clients, url, trace))
    assert approved["status"] == "published", approved
    assert approved["artifact_verification"] == "verified"
    tools = clients.tools(WORKSPACE, trace)
    assert any(tool["name"] == "query_v_net_by_region" for tool in tools)
    # R12: ordinary Ask is served by the active release, through the Synapse-generated server.
    for _ in range(2):
        _, served = ask(clients, "Net sales by region after refunds")
        assert served["status"] == "success", served
        assert served["release"]["proposal_id"] == proposal["id"], served.get("release")
        assert served["release"]["rehearsal_id"] == rehearsed["rehearsal_id"]
        assert served["transport"] == "synapse"
        assert {item["generated_tool"] for item in served["transport_trace"]} >= {"call"}
        assert all(item["server"] == "synapseiq_governed" for item in served["transport_trace"])
        assert {row["region"]: round(row["net_revenue"] * 100) for row in served["result"]["rows"]} == {
            "South": 55500, "North": 43000, "West": 46000}
    store_evidence("ask_release", {key: served.get(key) for key in ("release", "transport", "transport_trace", "result")})
    digest = clients.request("POST", f"{url}/v1/schedule", REVIEWER, trace, json={**body, "workflow": "digest"})
    assert digest["type"] == "automation.digest"
    anomaly = clients.request("POST", f"{url}/v1/schedule", REVIEWER, trace, json={**body, "workflow": "anomaly"})
    assert anomaly["observations"][0]["triggered"]
    assert clients.request("POST", f"{url}/v1/schedule", REVIEWER, trace, json={**body, "workflow": "anomaly"}) == anomaly
    timeline = clients.request("GET", f"{url}/v1/activity", ANALYST, trace, params=params)["records"]
    alert = next(row["data"] for row in timeline if row["data"]["type"] == "automation.anomaly"
                 and row["data"]["source_run_id"] == trace)
    assert "observed" not in alert and "dataset_id" not in alert
    pack = clients.request("GET", f"{url}/v1/packs/retail", ANALYST, trace, params=params)
    assert pack["version"] and pack["name"] == "retail"
    result = clients.request("POST", proposal_url, REVIEWER, trace, json={
        **decision, "action": "rollback", "decision_id": str(uuid4()),
    })["data"]
    assert result["status"] == "rolled_back", result
    assert any(tool["name"] == "query_v_net_by_region" for tool in clients.tools(WORKSPACE, trace)) == had_view
    selected = trace_evaluations(clients, url, trace)
    store_evidence("curator", selected)
    by_stage = {entry["stage"]: entry for entry in selected}
    assert {"baseline", "candidate", "restored"} <= by_stage.keys()
    assert len({entry["suite_sha256"] for entry in by_stage.values()}) == 1
    baseline, candidate = by_stage["baseline"], by_stage["candidate"]
    assert candidate["artifact_coverage"]["exercised"] > 0
    assert candidate["artifact_coverage"]["correct"] > 0
    assert candidate["by_mode"]["auto"]["correct"] >= baseline["by_mode"]["auto"]["correct"]


def test_reference_runner_structure(stack, monkeypatch):
    monkeypatch.setenv("LOCAL_EVAL_TOKEN", "dev-evaluator-compare")
    clients, _ = stack
    result = run_suite(clients, WORKSPACE, str(uuid4()))
    assert result["source"] == "fixture"
    assert result["total"] == 96
    assert set(result["by_mode"]) == {"auto", "typed", "sql"}


def test_real_regression_triggers_automatic_rollback(stack):
    clients, curator = stack
    trace = str(uuid4())
    had_view = any(tool["name"] == "query_v_net_by_region" for tool in clients.tools(WORKSPACE, trace))
    proposal = str(uuid4())
    clients.save(WORKSPACE, "proposals", proposal, {
        "type": "view", "key": "v_net_by_region", "status": "pending", "workspace_id": WORKSPACE,
        "source_run_id": trace, "correlation_id": trace, "source": "synthetic-regression-test",
        "definition": {"source": "curated.order_facts", "group_by": ["region"],
                       "metrics": {"net_revenue": ["max", "net_amount"]}},
    }, trace)
    # A protected view's wrong candidate is now stopped by private rehearsal, before activation;
    # post-publication automatic rollback stays covered by tests/curator/test_workflow.py.
    rehearsed = clients.request("POST", f"{curator}/v1/proposals/{proposal}/rehearsals", STEWARD, trace, json={
        "workspace_id": WORKSPACE, "attempt_id": trace, "correlation_id": trace})["data"]
    store_evidence("rehearsal_blocked_max", rehearsed["rehearsal"])
    assert rehearsed["status"] == "rehearsal_failed"
    assert rehearsed["rehearsal"]["passed_cases"] < rehearsed["rehearsal"]["total_cases"]
    endpoint = f"{curator}/v1/proposals/{proposal}/decisions"
    body = {"workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve",
            "correlation_id": trace}
    with pytest.raises(RemoteFailure) as blocked:
        clients.request("POST", endpoint, REVIEWER, trace, json=body)
    assert (blocked.value.status, blocked.value.code) == (409, "rehearsal_required")
    assert ("query_v_net_by_region" in {tool["name"] for tool in clients.tools(WORKSPACE, trace)}) == had_view


def test_gross_as_net_candidate_is_blocked_before_activation(stack):
    clients, curator = stack
    trace = str(uuid4())
    policy = clients.request("GET", f"{curator}/v1/releases/policy", REVIEWER, trace,
                             params={"workspace_id": WORKSPACE})
    before = policy["active"]["copilot_views.v_net_by_region"]
    proposal = str(uuid4())
    clients.save(WORKSPACE, "proposals", proposal, {
        "type": "view", "key": "v_net_by_region", "status": "pending", "workspace_id": WORKSPACE,
        "source_run_id": trace, "correlation_id": trace, "source": "gross-as-net-control",
        "definition": {"source": "curated.order_facts", "group_by": ["region"],
                       "metrics": {"net_revenue": ["sum", "order_amount"]}},
    }, trace)
    rehearsed = clients.request("POST", f"{curator}/v1/proposals/{proposal}/rehearsals", STEWARD, trace, json={
        "workspace_id": WORKSPACE, "attempt_id": trace, "correlation_id": trace})["data"]
    store_evidence("rehearsal_blocked_gross", rehearsed["rehearsal"])
    assert rehearsed["status"] == "rehearsal_failed"
    assert rehearsed["blocked_reason"].startswith("R03: North is 40.00 higher than net revenue (142.50 observed, 102.50 expected)")
    r03 = next(case for case in rehearsed["rehearsal"]["cases"] if case["case_id"] == "R03")
    assert r03["reason"] == "gross_not_net"
    with pytest.raises(RemoteFailure) as refused:
        clients.request("POST", f"{curator}/v1/proposals/{proposal}/decisions", REVIEWER, trace, json={
            "workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve", "correlation_id": trace})
    assert refused.value.code == "rehearsal_required"
    after = clients.request("GET", f"{curator}/v1/releases/policy", REVIEWER, trace,
                            params={"workspace_id": WORKSPACE})["active"]["copilot_views.v_net_by_region"]
    assert after == before


def test_semantic_pack_metadata_and_rejection(stack):
    clients, curator = stack
    trace = str(uuid4())
    scope = {"workspace_id": WORKSPACE}
    body = {**scope, "run_id": trace, "correlation_id": trace}
    staged = clients.request("POST", f"{curator}/v1/packs/retail/proposals", REVIEWER, trace, json=body)
    proposals = clients.request("GET", f"{curator}/v1/proposals", REVIEWER, trace, params=scope)["records"]
    glossary = next(p for p in proposals if p["id"] in staged["proposal_ids"] and p["data"]["type"] == "glossary")
    description = next(p for p in proposals if p["id"] in staged["proposal_ids"] and p["data"]["type"] == "description")

    def review(record, action):
        return clients.request("POST", f"{curator}/v1/proposals/{record['id']}/decisions", REVIEWER, trace,
                              json={**scope, "action": action, "decision_id": str(uuid4()),
                                    "correlation_id": trace})["data"]

    assert review(description, "reject")["status"] == "rejected"
    accepted = review(glossary, "approve")
    assert accepted["status"] == "published"
    entries = clients.backend_request("GET", WORKSPACE, "glossary", trace, ANALYST)["entries"]
    assert any(item["term"] == "net revenue" for item in entries)
    restored = review(glossary, "rollback")
    assert restored["status"] == "rolled_back"
    entries = clients.backend_request("GET", WORKSPACE, "glossary", trace, ANALYST)["entries"]
    assert all(item["term"] != "net revenue" for item in entries)
    store_evidence("semantic_pack", {"pack": accepted["source"], "glossary_result": restored["status"],
                                     "description_result": "rejected",
                                     "evaluations": trace_evaluations(clients, curator, trace)})


def test_background_publication_reports_progress_and_scoped_evaluation(stack):
    import time
    clients, curator = stack
    trace = str(uuid4())
    proposal = str(uuid4())
    clients.save(WORKSPACE, "proposals", proposal, {
        "type": "glossary", "key": "net revenue", "status": "pending", "workspace_id": WORKSPACE,
        "source_run_id": trace, "correlation_id": trace, "source": "background-test",
        "definition": {"term": "net revenue", "definition": "Order amount less refunds, at order grain."},
    }, trace)
    body = {"workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve",
            "correlation_id": trace, "background": True}
    queued = clients.request("POST", f"{curator}/v1/proposals/{proposal}/decisions", REVIEWER, trace, json=body)
    assert queued["status"] == "queued" and queued["operation_id"]
    seen, result = set(), queued
    deadline = time.monotonic() + 240
    while result.get("status") == "queued" and time.monotonic() < deadline:
        time.sleep(1)
        result = clients.request("GET", f"{curator}/v1/operations/{queued['operation_id']}", REVIEWER, trace,
                                 params={"workspace_id": WORKSPACE})
        if result.get("progress"):
            seen.add(result["progress"])
    assert result.get("status") != "queued", "background publication did not finish"
    assert result["data"]["status"] in {"published", "rolled_back"}, result["data"]
    assert seen, "no lifecycle progress was reported while queued"
    stages = {entry["stage"]: entry for entry in trace_evaluations(clients, curator, trace)}
    assert stages["baseline"]["scope"] == "targeted"
    assert stages["baseline"]["total"] < stages["baseline"]["suite_cases"] * 2
    if result["data"]["status"] == "published":
        clients.request("POST", f"{curator}/v1/proposals/{proposal}/decisions", REVIEWER, trace, json={
            **body, "decision_id": str(uuid4()), "action": "rollback", "background": False})


def test_verified_query_is_reviewed_validated_reused_and_retired(stack):
    clients, curator = stack
    trace = str(uuid4())
    question = "Category leaderboard by distinct order volume, " + trace[:8]
    sql = ("SELECT category, COUNT(order_id) AS orders FROM curated.orders "
           "GROUP BY category ORDER BY COUNT(order_id) DESC")
    _, before = ask(clients, question)
    assert not (before["status"] == "success" and before.get("tool") == "run_readonly_sql"), before

    # Suggesting needs no reviewer role, but the example stays unused until reviewed.
    suggested = clients.request("POST", f"{curator}/v1/examples", ANALYST, trace, json={
        "workspace_id": WORKSPACE, "run_id": trace, "correlation_id": trace, "question": question, "sql": sql})
    proposal = suggested["proposal_ids"][0]
    _, pending = ask(clients, question)
    assert pending.get("tool") != "run_readonly_sql"

    endpoint = f"{curator}/v1/proposals/{proposal}/decisions"
    approved = clients.request("POST", endpoint, REVIEWER, trace, json={
        "workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve", "correlation_id": trace})["data"]
    assert approved["status"] == "published", approved
    _, after = ask(clients, question)
    assert after["status"] == "success" and after["tool"] == "run_readonly_sql", after
    assert comparable_rows(after["result"])

    rolled = clients.request("POST", endpoint, REVIEWER, trace, json={
        "workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "rollback", "correlation_id": trace})["data"]
    assert rolled["status"] == "rolled_back", rolled
    _, retired = ask(clients, question)
    assert retired.get("tool") != "run_readonly_sql"


def test_unsafe_verified_query_fails_validation(stack):
    clients, curator = stack
    trace = str(uuid4())
    suggested = clients.request("POST", f"{curator}/v1/examples", ANALYST, trace, json={
        "workspace_id": WORKSPACE, "run_id": trace, "correlation_id": trace,
        "question": "Remove stale orders " + trace[:8], "sql": "DELETE FROM curated.orders WHERE 1=1"})
    proposal = suggested["proposal_ids"][0]
    result = clients.request("POST", f"{curator}/v1/proposals/{proposal}/decisions", REVIEWER, trace, json={
        "workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve", "correlation_id": trace})["data"]
    assert result["status"] == "failed" and result["validation_error"], result


def test_guard_rejection_explains_fix_and_alias_ordering_works(stack):
    clients, _ = stack
    _, typo = ask(clients, '/tool run_readonly_sql {"sql": "SELECT categry FROM curated.orders"}')
    assert typo["status"] in {"denied", "error"} and "Did you mean: category?" in typo["answer"], typo
    _, ordered = ask(clients, '/tool run_readonly_sql {"sql": "SELECT category, COUNT(order_id) AS orders '
                              'FROM curated.orders GROUP BY category ORDER BY orders DESC"}')
    assert ordered["status"] == "success", ordered
    counts = [row["orders"] for row in ordered["result"]["rows"]]
    assert counts == sorted(counts, reverse=True)


def test_value_profiles_are_exposed_only_where_safe(stack):
    clients, _ = stack
    def values(token):
        tools = clients.backend_request("GET", WORKSPACE, "tools", str(uuid4()), token)["tools"]
        return {tool["name"]: tool.get("column_values", {}) for tool in tools}
    analyst = values(ANALYST)
    assert "Electronics" in analyst["query_orders"]["category"]
    assert all("email" not in profile for profile in analyst.values())
    south = values("dev-south")
    assert "column_values" not in json.dumps(south.get("query_orders", {})) and not south.get("query_orders")


def test_recommendations_are_planner_checked_and_prefer_verified_queries(stack):
    clients, curator = stack
    trace = str(uuid4())
    listed = clients.request("GET", f"{clients.chat}/v1/chat/{WORKSPACE}/recommendations", ANALYST, trace)
    items = listed["recommendations"]
    assert 1 <= len(items) <= 4 and all(item["tool"] for item in items)
    for item in items[:2]:
        _, answer = ask(clients, item["question"])
        assert answer["status"] == "success", (item, answer)
    question = "Order count leaderboard per category, " + trace[:8]
    proposal = clients.request("POST", f"{curator}/v1/examples", ANALYST, trace, json={
        "workspace_id": WORKSPACE, "run_id": trace, "correlation_id": trace, "question": question,
        "sql": "SELECT category, COUNT(order_id) AS orders FROM curated.orders GROUP BY category"})["proposal_ids"][0]
    endpoint = f"{curator}/v1/proposals/{proposal}/decisions"
    decision = {"workspace_id": WORKSPACE, "action": "approve", "correlation_id": trace}
    clients.request("POST", endpoint, REVIEWER, trace, json={**decision, "decision_id": str(uuid4())})
    try:
        verified = clients.request("GET", f"{clients.chat}/v1/chat/{WORKSPACE}/recommendations", ANALYST, trace)
        assert verified["recommendations"][0]["source"] == "verified"
        assert any(item["question"] == question for item in verified["recommendations"])
    finally:
        clients.request("POST", endpoint, REVIEWER, trace, json={**decision, "action": "rollback",
                                                                 "decision_id": str(uuid4())})


def test_answers_cite_reviewed_definition_versions_and_explain_sql(stack):
    clients, curator = stack
    trace = str(uuid4())
    scope = {"workspace_id": WORKSPACE}
    staged = clients.request("POST", f"{curator}/v1/packs/retail/proposals", REVIEWER, trace,
                             json={**scope, "run_id": trace, "correlation_id": trace})
    proposals = clients.request("GET", f"{curator}/v1/proposals", REVIEWER, trace, params=scope)["records"]
    glossary = next(p for p in proposals if p["id"] in staged["proposal_ids"] and p["data"]["type"] == "glossary")

    def review(action):
        return clients.request("POST", f"{curator}/v1/proposals/{glossary['id']}/decisions", REVIEWER, trace,
                               json={**scope, "action": action, "decision_id": str(uuid4()), "correlation_id": trace})

    assert review("approve")["data"]["status"] == "published"
    try:
        published = next(e for e in clients.backend_request("GET", WORKSPACE, "glossary", trace, ANALYST)["entries"]
                         if e["term"] == "net revenue")
        _, answer = ask(clients, "Show net revenue by region")
        assert answer["status"] == "success", answer
        used = {d["term"]: d for d in answer.get("definitions_used", [])}
        assert used["net revenue"]["version"] == published["version"] and used["net revenue"]["id"] == published["id"]
        assert answer["sql_explanation"] and answer["sql_explanation"][0].startswith("Reads ")
        assert answer["result"]["estimate"]["rows_scanned"] >= 1
        assert answer["plan"]["tool"].startswith(("query_", "run_readonly_sql"))
    finally:
        assert review("rollback")["data"]["status"] == "rolled_back"


def test_scheduled_report_runs_as_owner_and_alerts(stack):
    clients, _ = stack
    trace = str(uuid4())
    report = {"question": f"Orders by region {trace[:8]}", "tool": "query_orders", "frequency": "hourly",
              "arguments": {"group_by": ["region"], "metrics": [{"op": "count", "column": "order_id", "alias": "n"}]},
              "alert": {"column": "n", "op": "gte", "threshold": 1}}
    created = clients.backend_request("POST", WORKSPACE, "subscriptions", trace, "dev-south", json=report)
    try:
        assert {row["region"] for row in created["last_run"]["preview"]} == {"South"}
        ran = clients.backend_request("POST", WORKSPACE, "subscriptions/run-due", trace, CURATOR,
                                      params={"force": "true"})
        assert ran["ran"] >= 1
        mine = clients.backend_request("GET", WORKSPACE, "subscriptions", trace, "dev-south")["subscriptions"]
        current = next(item for item in mine if item["id"] == created["id"])
        assert current["last_run"]["triggered"] and {row["region"] for row in current["last_run"]["preview"]} == {"South"}
        assert len(current["alerts"]) >= 2
        with pytest.raises(RemoteFailure):
            clients.backend_request("POST", WORKSPACE, "subscriptions/run-due", trace, ANALYST)
    finally:
        clients.backend_request("DELETE", WORKSPACE, f"subscriptions/{created['id']}", trace, "dev-south")


def test_unclear_questions_offer_verified_choices(stack):
    clients, _ = stack
    for token in (ANALYST, "dev-south"):
        _, unclear = ask(clients, "How are we doing?", token)
        assert unclear["status"] == "clarification", unclear
        choices = unclear.get("choices") or []
        assert 1 <= len(choices) <= 4, unclear
        for choice in choices[:2]:  # every offered option is answerable under this caller's access
            _, answered = ask(clients, choice, token)
            assert answered["status"] == "success", (token, choice, answered.get("answer"))
