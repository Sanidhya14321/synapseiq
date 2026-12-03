import hashlib
import json

import pytest

from curator.clients import RemoteFailure
from eval.compare import compare
from eval.run_eval import run_suite


def test_reference_stays_in_runner_and_artifact_may_be_proven_by_sql_source(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps({
        "version": "unit", "tolerance": 0.001,
        "cases": [{"id": "synthetic", "tier": "business", "question": "What is this synthetic metric?",
                   "reference_sql": "SELECT 4", "expected": [[4]]}],
    }))
    monkeypatch.setenv("EVAL_SUITE_PATH", str(path))

    class Fixture:
        local = True
        chat = "http://fixture-chat"

        def evaluator_token(self):
            return "synthetic-test-token"

        def request(self, method, url, token, request_id, *, json):
            assert set(json) == {"thread_id", "request_id", "question", "mode", "curator_opt_in"}
            assert json["curator_opt_in"] is False
            return {"status": "success", "tool": "run_readonly_sql", "result": {
                "rows": [{"metric": 4}], "sources": [{"object_name": "copilot_views.changed"}],
            }}

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    evidence = run_suite(Fixture(), "retail", "run", ("auto",), published_tool="query_changed", expected_suite_sha256=digest)
    assert evidence["suite_sha256"] == digest
    assert evidence["artifact_coverage"] == {"tool": "query_changed", "exercised": 1, "correct": 1}
    assert "observed_rows" not in evidence["cases"][0]
    with pytest.raises(RemoteFailure, match="evaluation_suite_changed"):
        run_suite(Fixture(), "retail", "run", ("auto",), expected_suite_sha256="different")


def test_comparison_uses_same_distinct_sealed_cases():
    row = {"case_id": "synthetic", "tier": "join", "mode": "auto", "correct": False, "status": "success"}
    before = {"source": "fixture", "suite_version": "unit", "suite_sha256": "same", "cases": [row]}
    after = {**before, "cases": [{**row, "correct": True}]}
    summary = compare(before, after)["by_mode"]["auto"]["tiers"]["join"]
    assert summary["newly_correct"] == ["synthetic"]
    assert summary["before_failures"] == {"successful_result_mismatch": 1}
    with pytest.raises(ValueError, match="same suite contents"):
        compare(before, {**after, "suite_sha256": "other"})
    with pytest.raises(ValueError, match="same distinct"):
        compare(before, {**after, "cases": after["cases"] * 2})


def test_scheduler_accepts_guid_audience_only_for_a_guid_application_uri():
    from curator.clients import scheduler_audiences

    identifier = "af512c50-b601-4e2f-9c31-c623356c8614"
    assert scheduler_audiences(f"api://{identifier}") == [f"api://{identifier}", identifier]
    assert scheduler_audiences(f"api://{identifier}/nested") == [f"api://{identifier}/nested"]


def test_scope_cases_targets_proposal_sources_with_tier_sanity(monkeypatch):
    from eval.run_eval import load_suite, scope_cases
    monkeypatch.delenv("CURATOR_EVAL_SCOPE", raising=False)
    _, suite = load_suite()
    tiers = {case["id"]: case["tier"] for case in suite["cases"]}
    view = {"type": "view", "key": "v_net_by_region",
            "definition": {"source": "curated.order_facts", "group_by": ["region"]}}
    selected = scope_cases(suite, view)
    assert selected and len(selected) < len(suite["cases"])
    assert {tiers[case_id] for case_id in selected} == set(tiers.values())
    assert all(case_id in selected for case_id, case in ((c["id"], c) for c in suite["cases"])
               if "curated.order_facts" in case.get("reference_sql", ""))
    glossary = scope_cases(suite, {"type": "glossary", "key": "net revenue", "definition": {}})
    assert all(case_id in glossary for case_id, tier in tiers.items() if tier == "business")
    assert scope_cases(suite, {"type": "view", "key": "x", "definition": {"source": "curated.unknown"}}) is None
    monkeypatch.setenv("CURATOR_EVAL_SCOPE", "full")
    assert scope_cases(suite, view) is None
