"""Measure a reviewed business definition on an independent sealed vocabulary suite."""
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx

from curator.clients import Clients
from eval.run_eval import run_suite


ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = "retail"


def test_reviewed_glossary_improves_held_out_semantics_and_reverts(monkeypatch):
    monkeypatch.setenv("EVAL_SUITE_PATH", str(ROOT / "eval/semantic_holdout.json"))
    trace, proposal_id = str(uuid4()), str(uuid4())
    workspace = {"workspace_id": WORKSPACE}
    curator = os.getenv("CURATOR_URL", "http://127.0.0.1:8001")
    definition = json.loads((ROOT / "curator/fixtures/merchant_settlement.json").read_text())
    with httpx.Client(timeout=120, trust_env=False) as http:
        clients = Clients(http)
        before = run_suite(clients, WORKSPACE, trace, ("auto", "typed", "sql"))
        clients.save(WORKSPACE, "proposals", proposal_id, {
            **definition, **workspace, "source": "synthetic-semantic-acceptance",
            "source_run_id": trace, "correlation_id": trace, "status": "pending",
        }, trace)

        def decide(action):
            return clients.request("POST", f"{curator}/v1/proposals/{proposal_id}/decisions",
                                   "dev-reviewer", trace, json={
                                       **workspace, "correlation_id": trace,
                                       "decision_id": str(uuid4()), "action": action,
                                   })

        approved = decide("approve")
        assert approved["data"]["status"] == "published"
        catalogue = clients.backend_request("GET", WORKSPACE, "glossary", trace, "dev-analyst")
        term = next(item for item in catalogue["entries"] if item["term"] == definition["key"])
        assert term["version"] == approved["data"]["published_revision"]
        after = run_suite(clients, WORKSPACE, trace, ("auto", "typed", "sql"),
                          expected_suite_sha256=before["suite_sha256"])
        rollback = decide("rollback")
        assert rollback["data"]["status"] == "rolled_back"
        restored = run_suite(clients, WORKSPACE, trace, ("auto", "typed", "sql"),
                             expected_suite_sha256=before["suite_sha256"])

    if output := os.getenv("SYNAPSEIQ_SEMANTIC_EVIDENCE_PATH"):
        Path(output).write_text(json.dumps({
            "baseline": before, "candidate": after, "restored": restored,
            "approved_proposal": approved, "rollback_proposal": rollback,
        }, indent=2) + "\n")
    for mode in ("auto", "typed", "sql"):
        baseline, candidate, reverted = [receipt["by_mode"][mode] for receipt in (before, after, restored)]
        assert candidate["correct"] > baseline["correct"]
        assert reverted["correct"] == baseline["correct"]
    assert after["by_mode"]["auto"]["correct"] == after["by_mode"]["auto"]["total"]
