import copy
import json
from pathlib import Path

import pytest

from curator.clients import RemoteFailure
from curator.service import Curator
from eval.run_eval import matching_rows


class MemoryBoundary:
    local = True

    def __init__(self):
        self.store = {}
        self.events = {}

    def get(self, workspace, kind, record_id, correlation):
        return copy.deepcopy(self.store.get((workspace, kind, record_id)))

    def records(self, workspace, kind, correlation, **params):
        return [copy.deepcopy(record) for (scope, table, _), record in self.store.items()
                if scope == workspace and table == kind
                and (not params.get("status") or record["data"].get("status") == params["status"])]

    def save(self, workspace, kind, record_id, data, correlation, version=None):
        key = (workspace, kind, record_id)
        previous = self.store.get(key)
        if previous and version is None and previous["data"] == data:
            return copy.deepcopy(previous)
        if (previous and previous["version"]) != version:
            raise RemoteFailure(409, "conflict")
        record = {"id": record_id, "data": data, "version": 1 if previous is None else version + 1}
        self.store[key] = copy.deepcopy(record)
        return record

    def tools(self, workspace, correlation):
        return [{"name": "query_order_facts", "object_name": "curated.order_facts"}]

    def refresh(self, event):
        if event["event_id"] in self.events:
            assert self.events[event["event_id"]] == event
        self.events[event["event_id"]] = copy.deepcopy(event)


def fixture(scores):
    boundary = MemoryBoundary()
    data = json.loads((Path(__file__).resolve().parents[2] / "curator/fixtures/signals.json").read_text())
    for label, items in data.items():
        for item in items:
            boundary.save("retail", label, item["id"], item["data"], "fixture")
    grades = iter(scores)

    def evaluate(*_args):
        score = next(grades)
        return {"correct": score, "total": 10, "accuracy": score / 10,
                "artifact_coverage": {"exercised": 1, "correct": 1}}

    return boundary, Curator(boundary, evaluate)


@pytest.mark.parametrize("scores, final_status, event_count", [
    ([4, 6], "published", 1),
    ([6, 3, 6], "rolled_back", 2),
])
def test_nightly_approval_and_automatic_rollback(scores, final_status, event_count):
    boundary, curator = fixture(scores)
    result = curator.run("retail", "nightly-a", "scheduler", "trace")
    assert len(result["proposal_ids"]) == 3
    assert curator.run("retail", "nightly-a", "scheduler", "trace") == result
    assert not boundary.events
    for proposal_id in result["proposal_ids"]:
        record = boundary.get("retail", "proposals", proposal_id, "trace")
        assert "question" not in record["data"]
        if record["data"]["type"] == "view":
            break
    result = curator.decide("retail", proposal_id, "approve-01", "approve", "reviewer", "trace")
    assert result["data"]["status"] == final_status
    assert len(boundary.events) == event_count
    assert curator.decide("retail", proposal_id, "approve-01", "approve", "reviewer", "trace") == result
    assert len(boundary.events) == event_count
    with pytest.raises(RemoteFailure) as rejected:
        curator.decide("retail", proposal_id, "approve-01", "approve", "other-reviewer", "trace")
    assert rejected.value.code == "decision_actor_mismatch"
    if final_status == "rolled_back":
        assert result["data"]["restored_correct"] == scores[0]
        assert result["data"]["rollback_reason"] == "evaluation_regression"


def test_reject_and_manual_metadata_rollback():
    boundary, curator = fixture([4, 4, 4])
    proposals = [boundary.get("retail", "proposals", item, "trace")
                 for item in curator.run("retail", "run", "reviewer", "trace")["proposal_ids"]]
    view = next(item for item in proposals if item["data"]["type"] == "view")
    reject = curator.decide("retail", view["id"], "reject-1", "reject", "reviewer", "trace")
    assert reject["data"]["status"] == "rejected"
    glossary = next(item for item in proposals if item["data"]["type"] == "glossary")
    approved = curator.decide("retail", glossary["id"], "approve-1", "approve", "reviewer", "trace")
    assert approved["data"]["status"] == "published"
    assert boundary.records("retail", "glossary", "trace")[0]["data"]["status"] == "active"
    rolled_back = curator.decide("retail", glossary["id"], "restore-1", "rollback", "reviewer", "trace")
    assert rolled_back["data"]["status"] == "rolled_back"
    assert boundary.records("retail", "glossary", "trace")[0]["data"]["status"] == "inactive"


def test_reference_matching_ignores_order_but_not_duplicates_or_projected_dimensions():
    assert matching_rows([["South", 5], ["West", 2]], [{"name": "West", "x": 2.000001},
                                                        {"name": "South", "x": 5}], 0.0001)
    assert not matching_rows([["South", 5], ["South", 5]], [["South", 5], ["West", 2]], 0.0001)
    assert not matching_rows([["South", 5]], [{"name": "South", "x": 5, "extra": 1}], 0.0001)


def test_queued_worker_replays_completed_run_and_preserves_identity():
    from automation.queue import enqueue, process_workspace

    _, curator = fixture([4, 6])
    first = enqueue(curator, "retail", "run", "queued-1", "scheduler", "trace", run_id="queued-1")
    assert first["data"]["status"] == "busy"
    process_workspace(curator, "retail")
    completed = enqueue(curator, "retail", "run", "queued-1", "scheduler", "trace", run_id="queued-1")
    assert completed["data"]["status"] == "completed"
    assert len(completed["data"]["result"]["proposal_ids"]) == 3
    with pytest.raises(RemoteFailure) as conflict:
        enqueue(curator, "retail", "run", "queued-1", "other", "trace", run_id="queued-1")
    assert conflict.value.code == "operation_id_conflict"


def test_evaluation_outage_resumes_published_candidate_without_rolling_back():
    boundary, curator = fixture([])
    grades = iter([19, RemoteFailure(503, "evaluation_dependency_unavailable"), 19])

    def evaluate(*_args):
        grade = next(grades)
        if isinstance(grade, RemoteFailure):
            raise grade
        return {"correct": grade, "total": 32, "accuracy": grade / 32,
                "artifact_coverage": {"exercised": 1, "correct": 1}}

    curator.evaluate = evaluate
    proposals = curator.run("retail", "measure", "scheduler", "trace")["proposal_ids"]
    view = next(item for item in proposals if boundary.get("retail", "proposals", item, "trace")["data"]["type"] == "view")
    with pytest.raises(RemoteFailure) as unavailable:
        curator.decide("retail", view, "approve", "approve", "reviewer", "trace")
    assert unavailable.value.code == "evaluation_dependency_unavailable"
    assert boundary.get("retail", "proposals", view, "trace")["data"]["status"] == "evaluating"
    assert len(boundary.events) == 1
    assert curator.decide("retail", view, "approve", "approve", "reviewer", "trace")["data"]["status"] == "published"
    assert len(boundary.events) == 1


def test_retry_with_new_decision_id_resumes_and_stale_lock_can_be_taken_over(monkeypatch):
    import curator.service as service
    boundary, curator = fixture([])
    grades = iter([19, RemoteFailure(503, "evaluation_dependency_unavailable"), 19, 19, 19, 19])

    def evaluate(*_args):
        grade = next(grades)
        if isinstance(grade, RemoteFailure):
            raise grade
        return {"correct": grade, "total": 32, "accuracy": grade / 32,
                "artifact_coverage": {"exercised": 1, "correct": 1}}

    curator.evaluate = evaluate
    proposals = curator.run("retail", "measure", "scheduler", "trace")["proposal_ids"]
    kinds = {item: boundary.get("retail", "proposals", item, "trace")["data"]["type"] for item in proposals}
    view = next(item for item, kind in kinds.items() if kind == "view")
    other = next(item for item, kind in kinds.items() if kind != "view")
    with pytest.raises(RemoteFailure):
        curator.decide("retail", view, "click-1", "approve", "reviewer", "trace")
    # Another reviewer's click and another proposal stay blocked while the lock is fresh.
    with pytest.raises(RemoteFailure) as blocked:
        curator.decide("retail", other, "click-x", "approve", "reviewer", "trace")
    assert blocked.value.code == "workspace_publication_in_progress"
    with pytest.raises(RemoteFailure):
        curator.decide("retail", view, "click-y", "approve", "other-reviewer", "trace")
    # The same reviewer clicking again with a fresh decision ID resumes the interrupted publication.
    assert curator.decide("retail", view, "click-2", "approve", "reviewer", "trace")["data"]["status"] == "published"
    assert len(boundary.events) == 1

    # A lock abandoned past its TTL no longer blocks the workspace.
    proposals = curator.run("retail", "measure-2", "scheduler", "trace")["proposal_ids"]
    pending = [item for item in proposals
               if boundary.get("retail", "proposals", item, "trace")["data"]["status"] == "pending"]
    lock_id = service.stable("retail", "publication_lock")
    lock = boundary.get("retail", "automations", lock_id, "trace")
    boundary.save("retail", "automations", lock_id, {"status": "busy", "operation": "abandoned", "locked_at": 0},
                  "trace", lock["version"])
    assert curator.decide("retail", pending[0], "late", "approve", "reviewer", "trace")["data"]["status"] in {
        "published", "rolled_back", "failed"}



def test_unexercised_view_remains_unverified_and_is_rolled_back():
    boundary, curator = fixture([])

    def evaluate(*_args):
        return {"correct": 20, "total": 32, "accuracy": 20 / 32,
                "artifact_coverage": {"exercised": 0, "correct": 0}}

    curator.evaluate = evaluate
    proposals = curator.run("retail", "uncovered", "scheduler", "trace")["proposal_ids"]
    view = next(item for item in proposals if boundary.get("retail", "proposals", item, "trace")["data"]["type"] == "view")
    result = curator.decide("retail", view, "approval", "approve", "reviewer", "trace")["data"]
    assert result["status"] == "rolled_back"
    assert result["artifact_verification"] == "unverified"
    assert result["rollback_reason"] == "evaluation_no_artifact_coverage"
    assert len(boundary.events) == 2


def test_restaging_reuses_open_proposals_and_allows_decided_ones_again():
    boundary, curator = fixture([])
    candidates = [{"type": "glossary", "key": "net revenue",
                   "definition": {"term": "net revenue", "definition": "Order amount less refunds."}}]
    first = curator.propose("retail", "stage-1", "reviewer", "trace", candidates, "retail@1")["proposal_ids"]
    again = curator.propose("retail", "stage-2", "reviewer", "trace", candidates, "retail@1")["proposal_ids"]
    assert again == first
    curator.decide("retail", first[0], "reject-1", "reject", "reviewer", "trace")
    fresh = curator.propose("retail", "stage-3", "reviewer", "trace", candidates, "retail@1")["proposal_ids"]
    assert fresh != first
    assert boundary.get("retail", "proposals", fresh[0], "trace")["data"]["status"] == "pending"
