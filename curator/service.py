"""Durable Curator runs, optimistic review, deployment and automatic regression recovery."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from curator.clients import Clients, RemoteFailure
from curator.logic import cluster, diagnose, signals
from eval.run_eval import comparable_rows, load_suite, run_suite, scope_cases

ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("uvicorn.error").getChild("curator")


def stable(*parts: str) -> str:
    return str(uuid5(NAMESPACE_URL, json.dumps(parts, separators=(",", ":"))))


def now() -> float:
    return datetime.now(timezone.utc).timestamp()


LOCK_TTL_SECONDS = int(os.getenv("CURATOR_LOCK_TTL_SECONDS", "900"))
IN_FLIGHT = {"approved", "publishing", "evaluating", "rolling_back", "rollback_evaluating"}
OPEN_STATUSES = IN_FLIGHT | {"pending", "rehearsing", "ready_for_review", "rehearsal_failed", "stale"}


def metadata_kind(proposal_type: str) -> str:
    return {"glossary": "glossary", "example": "examples"}.get(proposal_type, "semantic")


class Curator:
    def __init__(self, clients: Clients, evaluate=run_suite):
        self.clients = clients
        self.evaluate = evaluate

    def notice(self, workspace: str, correlation: str, key: str, data: dict) -> None:
        self.clients.save(workspace, "activity", stable(workspace, key), data, correlation)
        LOG.info("activity type=%s workspace=%s source_run_id=%s correlation_id=%s actor=%s",
                 data.get("type"), workspace, data.get("source_run_id"), correlation, data.get("actor"))

    def discover_sources(self, workspace: str, correlation: str) -> set[str]:
        sources = set()
        for tool in self.clients.tools(workspace, correlation):
            source = tool.get("object_name") or tool.get("source")
            if isinstance(source, str):
                sources.add(source)
            if tool["name"].startswith("query_"):
                sources.add("curated." + tool["name"].removeprefix("query_"))
        return sources

    def propose(self, workspace: str, run: str, actor: str, correlation: str,
                candidates: list[dict], source: str) -> dict:
        proposal_ids = []
        open_ids = self._open_proposals(workspace, correlation)
        for candidate in candidates:
            # An identical proposal still awaiting review (pending or in flight) is reused rather than
            # duplicated in the queue. Decided proposals may be proposed again.
            reuse = open_ids.get(self._proposal_key(candidate))
            if reuse:
                proposal_ids.append(reuse)
                continue
            proposal_id = stable(workspace, run, candidate["type"], candidate["key"])
            data = {**candidate, "status": "pending", "source": source, "source_run_id": run,
                    "workspace_id": workspace, "requested_by": actor, "correlation_id": correlation}
            existing = self.clients.get(workspace, "proposals", proposal_id, correlation)
            if existing is None:
                self.clients.save(workspace, "proposals", proposal_id, data, correlation)
            proposal_ids.append(proposal_id)
        if proposal_ids:
            self.notice(workspace, correlation, run + ":proposed", {
                "type": "curator.proposed", "workspace_id": workspace, "source_run_id": run,
                "proposal_ids": sorted(proposal_ids), "actor": actor, "correlation_id": correlation,
            })
        return {"run_id": run, "proposal_ids": sorted(proposal_ids)}

    @staticmethod
    def _proposal_key(proposal: dict) -> tuple:
        return (proposal.get("type"), proposal.get("key"),
                json.dumps(proposal.get("definition"), sort_keys=True, separators=(",", ":")))

    def _open_proposals(self, workspace: str, correlation: str) -> dict:
        latest = {}
        for version in self.clients.records(workspace, "proposals", correlation, limit=100):
            if version["version"] >= latest.get(version["id"], {}).get("version", -1):
                latest[version["id"]] = version
        return {self._proposal_key(item["data"]): item["id"] for item in latest.values()
                if item["data"].get("status") in OPEN_STATUSES}

    def run(self, workspace: str, run: str, actor: str, correlation: str) -> dict:
        run_key = stable(workspace, "curator_run", run)
        prior = self.clients.get(workspace, "automations", run_key, correlation)
        if prior and (prior["data"]["actor"], prior["data"]["correlation_id"]) != (actor, correlation):
            raise RemoteFailure(409, "curator_run_id_conflict")
        if prior and prior["data"]["status"] == "completed":
            return prior["data"]["result"]
        if prior is None:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
            questions = self.clients.records(workspace, "questions", correlation, since=cutoff, limit=100)
            feedback = self.clients.records(workspace, "feedback", correlation, since=cutoff, limit=100)
            eligible = [row for row in questions
                        if (row["data"].get("curator_opt_in") is True or row["data"].get("share_with_curator") is True)
                        and row["data"].get("purpose") != "evaluation"]
            raw = signals(eligible, feedback, int(os.getenv("CURATOR_SLOW_THRESHOLD_MS", "8000")))
            frozen = []
            for row in reversed(raw[-100:]):
                condensed = {**row, "terms": sorted(term[:40] for term in row["terms"])[:35],
                             "dataset_ids": row["dataset_ids"][:2], "sources": row["sources"][:3]}
                if len(json.dumps([condensed, *frozen])) > 48_000:
                    break
                frozen.insert(0, condensed)
            prior = self.clients.save(workspace, "automations", run_key, {
                "status": "running", "actor": actor, "correlation_id": correlation,
                "observations": frozen, "sources": sorted(self.discover_sources(workspace, correlation))[:300],
            }, correlation)
        snapshot = prior["data"]
        if "candidates" not in snapshot:
            observations = [{**row, "terms": set(row["terms"])} for row in snapshot["observations"]]
            drafts = self._diagnose(workspace, run, actor, correlation, observations, set(snapshot["sources"]))
            prior = self.clients.save(workspace, "automations", run_key, {
                "status": "running", "actor": actor, "correlation_id": correlation, "candidates": drafts,
            }, correlation, prior["version"])
        result = self.propose(workspace, run, actor, correlation, prior["data"]["candidates"], "failures")
        self.clients.save(workspace, "automations", run_key, {
            "status": "completed", "actor": actor, "correlation_id": correlation, "result": result,
        }, correlation, prior["version"])
        return result

    def _diagnose(self, workspace: str, run: str, actor: str, correlation: str,
                  observations: list[dict], known: set[str]) -> list[dict]:
        candidates: dict[tuple, dict] = {}
        if not self.clients.local and getattr(self.clients, "deployment", "") and len(observations) >= 2:
            vectors = self.clients.embeddings([" ".join(sorted(row["terms"]))[:500] for row in observations], correlation)
            indexed = {row["id"]: row for row in observations}
            groups = [[indexed[item] for item in group if item in indexed] for group in self.clients.spark_clusters({
                "workspace_id": workspace, "job_id": stable(workspace, run, "spark-cluster"),
                "actor": actor, "correlation_id": correlation,
                "items": [{"id": row["id"], "embedding": vector}
                          for row, vector in zip(observations, vectors, strict=True)],
            })]
            groups = [group for group in groups if len(group) >= 2]
        else:
            groups = cluster(observations)
        for group in groups:
            proposals = diagnose(group, known)
            if not proposals and not self.clients.local:
                proposals = self.clients.generated_context(group, known, correlation)
            for proposal in proposals:
                key = (proposal["type"], proposal["key"])
                if key in candidates:
                    existing = candidates[key]
                    existing["evidence_ids"] = sorted(set(existing["evidence_ids"] + proposal["evidence_ids"]))
                    existing["dataset_ids"] = sorted(set(existing["dataset_ids"] + proposal["dataset_ids"]))
                    for reason, count in proposal.get("signal_counts", {}).items():
                        existing.setdefault("signal_counts", {})
                        existing["signal_counts"][reason] = existing["signal_counts"].get(reason, 0) + count
                else:
                    candidates[key] = proposal
        return list(candidates.values())

    @staticmethod
    def pack_manifest(name: str) -> dict:
        if name not in {"retail", "bfsi"}:
            raise RemoteFailure(404, "unknown_pack")
        return json.loads((ROOT / "automation" / "packs" / f"{name}.json").read_text())

    def pack(self, workspace: str, name: str, run: str, actor: str, correlation: str) -> dict:
        pack = self.pack_manifest(name)
        known = self.discover_sources(workspace, correlation)
        if any(candidate["definition"].get("source", candidate["definition"].get("object_name")) not in known
               for candidate in pack["proposals"]):
            raise RemoteFailure(409, "pack_source_not_registered")
        return self.propose(workspace, run, actor, correlation, pack["proposals"], f"{name}@{pack['version']}")

    def record_eval(self, workspace: str, operation: str, stage: str, correlation: str,
                    published_at: float | None = None,
                    newly_answerable: set[tuple[str, str]] | None = None,
                    published_tool: str | None = None, expected_suite_sha256: str | None = None,
                    case_ids: list[str] | None = None) -> dict:
        evaluation_id = stable(workspace, operation, stage)
        stored = self.clients.get(workspace, "evaluations", evaluation_id, correlation)
        if stored:
            if expected_suite_sha256 and stored["data"].get("suite_sha256") != expected_suite_sha256:
                raise RemoteFailure(503, "evaluation_suite_changed")
            return stored["data"]
        modes = ("auto", "typed") if stage != "restored" else ("auto",)
        args = (self.clients, workspace, correlation, modes, published_at, newly_answerable, published_tool,
                expected_suite_sha256)
        # Targeted scope is optional so injected evaluators with the older signature keep working.
        data = self.evaluate(*args, case_ids) if case_ids else self.evaluate(*args)
        guard_result = data.get("by_mode", {}).get("auto", data)
        data.update({"guard_correct": guard_result["correct"], "guard_mode": "auto", "stage": stage, "source_run_id": operation, "workspace_id": workspace,
                     "correlation_id": correlation})
        return self.clients.save(workspace, "evaluations", evaluation_id, data, correlation)["data"]

    def _metadata(self, workspace: str, proposal: dict, operation: str, actor: str,
                  correlation: str, rollback: bool) -> dict:
        kind = metadata_kind(proposal["type"])
        record_id = stable(workspace, kind, proposal["key"])
        current = self.clients.get(workspace, kind, record_id, correlation)
        if rollback:
            desired = dict(proposal.get("previous_definition") or
                           {**proposal["definition"], "status": "inactive"})
        else:
            desired = {**proposal["definition"], "status": "active"}
        desired.update({"operation_id": operation, "actor": actor, "source_run_id": proposal["source_run_id"],
                        "workspace_id": workspace, "correlation_id": correlation})
        if current and current["data"].get("operation_id") == operation:
            version = current["version"]
        else:
            saved = self.clients.save(workspace, kind, record_id, desired, correlation,
                                      current["version"] if current else None)
            version = saved["version"]
        event = {"event_id": operation, "workspace_id": workspace, "actor": actor,
                 "correlation_id": correlation, "source_run_id": operation, "object_id": record_id,
                 "event_type": "semantic_rolled_back" if rollback else "semantic_updated"}
        self.clients.refresh(event)
        return {"revision": version, "event_id": operation}

    def _view(self, workspace: str, proposal: dict, operation: str, actor: str,
              correlation: str, action: str) -> dict:
        request = {"operation_id": operation, "workspace_id": workspace, "actor": actor,
                   "correlation_id": correlation, "action": action, "name": proposal["key"],
                   "expected_revision": proposal.get("published_revision") if action == "rollback"
                   else proposal.get("previous_revision")}
        if action == "rollback":
            request["target_revision"] = proposal.get("previous_revision")
        else:
            request["definition"] = proposal["definition"]
        if self.clients.local or not getattr(self.clients, "deployment", ""):
            # Governed backend events publish views (fixture and PostgreSQL warehouse); no external publisher.
            if action == "validate":
                schemas = {item["name"] for item in self.clients.tools(workspace, correlation)}
                if "query_" + proposal["definition"]["source"].split(".")[-1] not in schemas:
                    raise RemoteFailure(422, "view_source_missing")
                return {"validated": True}
            restoring = proposal.get("previous_definition") if action == "rollback" else proposal["definition"]
            event = {"event_id": operation, "workspace_id": workspace, "actor": actor,
                     "correlation_id": correlation, "source_run_id": operation,
                     "object_id": "copilot_views." + proposal["key"],
                     "event_type": "fixture.view_published" if restoring else "fixture.view_removed"}
            if restoring:
                event["definition"] = restoring
            if proposal.get("rehearsal_id") and action == "rollback":
                event["release"] = {"proposal_id": proposal["proposal_id"], "kind": "rollback",
                                    "expected_revision": proposal.get("published_revision_fingerprint") or ""}
            elif proposal.get("rehearsal_id"):
                event["release"] = {"proposal_id": proposal["proposal_id"], "rehearsal_id": proposal["rehearsal_id"],
                                    "expected_revision": proposal.get("rehearsal_base_revision") or ""}
            self.clients.refresh(event)
            return {"revision": proposal.get("previous_revision") if action == "rollback" else operation,
                    "event_id": operation}
        response = self.clients.publish(request)
        if action != "validate":
            self.clients.refresh(response["event"])
        return response

    def release_policy(self, workspace: str, correlation: str) -> dict:
        if not hasattr(self.clients, "backend_request"):  # In-memory boundaries publish no protected views.
            return {"protected_views": [], "active": {}}
        try:
            return self.clients.backend_request("GET", workspace, "releases/policy", correlation)
        except RemoteFailure as failure:
            if failure.status == 404:
                return {"protected_views": [], "active": {}}
            raise

    @staticmethod
    def protected_name(proposal: dict, policy: dict) -> str | None:
        name = "copilot_views." + proposal.get("key", "")
        return name if proposal.get("type") == "view" and name in policy.get("protected_views", []) else None

    def rehearse(self, workspace: str, proposal_id: str, attempt_id: str, actor: str, correlation: str) -> dict:
        """Private rehearsal of a protected view candidate; the stager is recorded as its submitter."""
        record = self.clients.get(workspace, "proposals", proposal_id, correlation)
        if not record:
            raise RemoteFailure(404, "proposal_not_found")
        data = record["data"]
        policy = self.release_policy(workspace, correlation)
        name = self.protected_name(data, policy)
        if not name:
            raise RemoteFailure(422, "not_protected")
        rehearsal_id = stable(workspace, proposal_id, attempt_id, "rehearsal")
        if data["status"] in {"ready_for_review", "rehearsal_failed"} and data.get("rehearsal_id") == rehearsal_id:
            return record
        # Re-staging a ready proposal re-runs the rehearsal and records the new stager.
        if data["status"] not in {"pending", "rehearsal_failed", "stale", "rehearsing", "ready_for_review"}:
            raise RemoteFailure(409, "invalid_proposal_transition")
        record = self.clients.save(workspace, "proposals", proposal_id, {
            **data, "status": "rehearsing", "proposal_id": proposal_id, "submitted_by": actor,
            "rehearsal_id": rehearsal_id}, correlation, record["version"])
        try:
            result = self.clients.backend_request("POST", workspace, "rehearsals", correlation, json={
                "name": name, "rehearsal_id": rehearsal_id, "proposal_id": proposal_id,
                "requested_by": actor, "definition": data["definition"]})
        except RemoteFailure as failure:
            self.clients.save(workspace, "proposals", proposal_id, {**record["data"], "status": "rehearsal_failed",
                              "rehearsal_error": failure.code}, correlation, record["version"])
            raise
        summary = {key: result.get(key) for key in (
            "status", "passed_cases", "total_cases", "blocked_reason", "base_revision", "candidate_sha256",
            "suite_version", "suite_sha256", "policy_fingerprint", "generator", "duration_ms", "error_code")}
        summary["cases"] = [{key: case.get(key) for key in (
            "case_id", "seed", "role", "control", "correct", "reason", "expected_cents", "observed_cents",
            "explanation")} for case in result.get("cases", [])]
        record = self.clients.save(workspace, "proposals", proposal_id, {
            **record["data"], "status": "ready_for_review" if result["status"] == "passed" else "rehearsal_failed",
            "rehearsal": summary, "rehearsal_base_revision": result.get("base_revision"),
            "blocked_reason": result.get("blocked_reason")}, correlation, record["version"])
        self.notice(workspace, correlation, rehearsal_id + ":rehearsed", {
            "type": "curator.rehearsed", "workspace_id": workspace, "proposal_id": proposal_id,
            "source_run_id": rehearsal_id, "actor": actor, "correlation_id": correlation,
            "status": result["status"], "blocked_reason": result.get("blocked_reason")})
        return record

    def _prior(self, workspace: str, proposal: dict, correlation: str) -> tuple:
        if proposal["type"] == "view":
            history = self.clients.records(workspace, "proposals", correlation, status="published", limit=100)
            matching = [entry for entry in history if entry["data"].get("type") == "view"
                        and entry["data"].get("key") == proposal["key"]]
            if matching:
                entry = max(matching, key=lambda item: item["data"].get("published_at", 0))
                return entry["data"]["published_revision"], entry["data"]["definition"]
            return None, None
        kind = metadata_kind(proposal["type"])
        record = self.clients.get(workspace, kind, stable(workspace, kind, proposal["key"]), correlation)
        return (record["version"], record["data"]) if record else (None, None)

    def _validate_example(self, workspace: str, proposal: dict, decision: str, correlation: str) -> None:
        """Dry-run a verified query through the read-only SQL guard before it can be published."""
        result = self.clients.backend_request(
            "POST", workspace, "tools/run_readonly_sql", stable(decision, "validate-example"),
            token=self.clients.evaluator_token(), json={"arguments": {"sql": proposal["definition"]["sql"]}})
        if not comparable_rows(result):
            raise RemoteFailure(422, "example_returned_no_rows")

    def suggest_example(self, workspace: str, run: str, actor: str, correlation: str,
                        question: str, sql: str) -> dict:
        key = " ".join(question.lower().split())[:200]
        return self.propose(workspace, run, actor, correlation, [
            {"type": "example", "key": key, "definition": {"question": question.strip(), "sql": sql.strip()}},
        ], f"user:{actor}")

    def _lock(self, workspace: str, lock_id: str, operation: str, correlation: str) -> None:
        lock = self.clients.get(workspace, "automations", lock_id, correlation)
        if lock and lock["data"].get("operation") == operation:
            return
        if lock and lock["data"].get("status") != "idle":
            # A holder that crashed or timed out never unlocks. After the TTL another decision may
            # take over; the abandoned proposal stays resumable by its own reviewer.
            stale = now() - lock["data"].get("locked_at", 0) > LOCK_TTL_SECONDS
            if not stale:
                raise RemoteFailure(409, "workspace_publication_in_progress")
            LOG.warning("taking over stale publication lock workspace=%s previous=%s correlation_id=%s",
                        workspace, lock["data"].get("operation"), correlation)
        self.clients.save(workspace, "automations", lock_id,
                          {"status": "busy", "operation": operation, "locked_at": now()},
                          correlation, lock["version"] if lock else None)

    def _unlock(self, workspace: str, lock_id: str, operation: str, correlation: str) -> None:
        lock = self.clients.get(workspace, "automations", lock_id, correlation)
        if lock and lock["data"].get("operation") == operation:
            self.clients.save(workspace, "automations", lock_id, {"status": "idle"},
                              correlation, lock["version"])

    def decide(self, workspace: str, proposal_id: str, decision_id: str, action: str, actor: str,
               correlation: str) -> dict:
        def update(record: dict, **changes):
            return self.clients.save(workspace, "proposals", proposal_id, {**record["data"], **changes},
                                     correlation, record["version"])

        record = self.clients.get(workspace, "proposals", proposal_id, correlation)
        if not record:
            raise RemoteFailure(404, "proposal_not_found")
        data = record["data"]
        decision = stable(workspace, proposal_id, decision_id, action)
        final_states = {"published", "rejected", "rolled_back"}
        lock_id = stable(workspace, "publication_lock")
        prior = data.get("decision_operation")
        if prior and prior != decision and data["status"] in IN_FLIGHT and data.get("decided_by") == actor:
            # The UI creates a new decision ID per click. Resume the interrupted operation for the
            # same reviewer and action instead of rejecting the retry as a conflicting transition.
            prior_action = "rollback" if data.get("rollback_reason") == "reviewer" else "approve"
            if prior_action == action:
                decision, decision_id = prior, data.get("decision_id", decision_id)
        if data.get("decision_operation") == decision and data.get("decided_by") != actor:
            raise RemoteFailure(409, "decision_actor_mismatch")
        if data.get("decision_operation") == decision and data["status"] in final_states | {"failed"}:
            self._unlock(workspace, lock_id, decision, correlation)
            return record
        expected = {"approve": "pending", "reject": "pending", "rollback": "published"}[action]
        protected = data.get("decision_operation") != decision and action in {"approve", "reject"} and \
            self.protected_name(data, policy := self.release_policy(workspace, correlation))
        if protected:
            # Protected views: rehearse first, a different reviewer decides, and the rehearsal's base
            # revision must still be active (compare-and-set before any publication work starts).
            if action == "reject" and data["status"] in {"pending", "ready_for_review", "rehearsal_failed", "stale"}:
                expected = data["status"]
            elif action == "approve":
                if data["status"] != "ready_for_review":
                    raise RemoteFailure(409, "rehearsal_required")
                if actor == data.get("submitted_by"):
                    raise RemoteFailure(403, "separation_of_duties")
                if policy["active"].get(protected) != data.get("rehearsal_base_revision"):
                    self.clients.save(workspace, "proposals", proposal_id, {**data, "status": "stale"},
                                      correlation, record["version"])
                    raise RemoteFailure(409, "rehearsal_stale")
                expected = "ready_for_review"
        if data["status"] != expected and data.get("decision_operation") != decision:
            raise RemoteFailure(409, "invalid_proposal_transition")
        if action == "reject":
            return update(record, status="rejected", decision_operation=decision,
                          decision_id=decision_id, decided_by=actor)
        self._lock(workspace, lock_id, decision, correlation)
        try:
            if data.get("decision_operation") != decision:
                previous_revision, previous_definition = (self._prior(workspace, data, correlation)
                                                           if action == "approve" else
                                                           (data.get("previous_revision"), data.get("previous_definition")))
                if action == "rollback" and self._prior(workspace, data, correlation)[0] != data.get("published_revision"):
                    raise RemoteFailure(409, "proposal_has_been_superseded")
                record = update(record, status="approved" if action == "approve" else "rolling_back",
                                decision_operation=decision, decision_id=decision_id, decided_by=actor,
                                previous_revision=previous_revision, previous_definition=previous_definition,
                                rollback_reason="reviewer" if action == "rollback" else None)
                data = record["data"]
        except RemoteFailure:
            latest = self.clients.get(workspace, "proposals", proposal_id, correlation)
            if not latest or latest["data"].get("decision_operation") != decision:
                self._unlock(workspace, lock_id, decision, correlation)
            raise
        apply = self._view if data["type"] == "view" else self._metadata
        if data["status"] == "approved":
            if data["type"] in {"view", "example"}:
                try:
                    if data["type"] == "view":
                        self._view(workspace, data, stable(decision, "validate"), actor, correlation, "validate")
                    else:
                        self._validate_example(workspace, data, decision, correlation)
                except RemoteFailure as failure:
                    # Policy rejections are permanent; only transient failures keep the decision resumable.
                    if failure.status not in {400, 403, 404, 422}:
                        raise
                    record = update(record, status="failed", validation_error=failure.code)
                    self._unlock(workspace, lock_id, decision, correlation)
                    return record
            scope = scope_cases(load_suite()[1], data)
            baseline = self.record_eval(workspace, decision, "baseline", correlation, case_ids=scope)
            record = update(record, status="publishing", baseline_correct=baseline["guard_correct"], eval_case_ids=scope,
                            baseline_suite_sha256=baseline.get("suite_sha256"), started_at=now(),
                            baseline_failed_cases=[[row["case_id"], row["mode"]] for row in baseline.get("cases", [])
                                                   if not row["correct"]])
            data = record["data"]
        if data["status"] == "publishing":
            arguments = (workspace, data, stable(decision, "publish"), actor, correlation)
            result = apply(*arguments, "publish" if data["type"] == "view" else False)
            publication_time = (result.get("event") or {}).get("published_at")
            published_at = datetime.fromisoformat(publication_time).timestamp() if publication_time else now()
            fingerprint = None
            if data.get("rehearsal_id"):
                fingerprint = self.release_policy(workspace, correlation)["active"].get("copilot_views." + data["key"])
            record = update(record, status="evaluating", published_at=published_at,
                            published_revision=result["revision"], publication_event_id=result["event_id"],
                            published_revision_fingerprint=fingerprint)
            data = record["data"]
        if data["status"] == "evaluating":
            failed = {tuple(case) for case in data.get("baseline_failed_cases", [])}
            tool = "query_" + data["key"] if data["type"] == "view" else None
            candidate = self.record_eval(workspace, decision, "candidate", correlation, data["published_at"],
                                         failed, tool, data.get("baseline_suite_sha256"),
                                         case_ids=data.get("eval_case_ids"))
            wrong = any(row.get("artifact_exercised") and not row["correct"]
                        and (row["case_id"], row["mode"]) not in failed for row in candidate.get("cases", []))
            coverage = candidate.get("artifact_coverage", {})
            reason = None
            if tool and not coverage.get("exercised"):
                reason = "evaluation_no_artifact_coverage"
            elif candidate["guard_correct"] < data["baseline_correct"] or wrong or (tool and not coverage.get("correct")):
                reason = "evaluation_regression"
            if reason:
                record = update(record, status="rolling_back", rollback_reason=reason,
                                artifact_verification="unverified" if reason == "evaluation_no_artifact_coverage" else "failed")
            else:
                self.notice(workspace, correlation, decision + ":published", {
                    "type": "curator.published", "workspace_id": workspace, "proposal_id": proposal_id,
                    "source_run_id": decision, "actor": actor, "correlation_id": correlation,
                    "event_id": data["publication_event_id"],
                })
                record = update(record, status="published", artifact_verification="verified" if tool else None)
            data = record["data"]
        if data["status"] == "rolling_back":
            arguments = (workspace, data, stable(decision, "rollback"), actor, correlation)
            result = apply(*arguments, "rollback" if data["type"] == "view" else True)
            record = update(record, status="rollback_evaluating", rollback_event_id=result["event_id"])
            data = record["data"]
        if data["status"] == "rollback_evaluating":
            restored = self.record_eval(workspace, decision, "restored", correlation,
                                        expected_suite_sha256=data.get("baseline_suite_sha256")
                                        if data.get("rollback_reason") != "reviewer" else None,
                                        case_ids=data.get("eval_case_ids"))
            self.notice(workspace, correlation, decision + ":rolled_back", {
                "type": "curator.rolled_back", "workspace_id": workspace, "proposal_id": proposal_id,
                "source_run_id": decision, "actor": actor, "correlation_id": correlation,
                "event_id": data["rollback_event_id"], "reason": data["rollback_reason"],
            })
            record = update(record, status="rolled_back", restored_correct=restored["guard_correct"])
        self._unlock(workspace, lock_id, decision, correlation)
        return record
