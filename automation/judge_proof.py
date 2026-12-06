"""Run the protected-release story against a live fixture stack and write a portable receipt.

Story: a gross-as-net candidate is blocked by private rehearsal before activation; the corrected
candidate passes for the full analyst and South roles, is approved by a different reviewer, serves
ordinary Ask through the 2nd Brain Labs Synapse-generated MCP server, and is rolled back. Every
number in the receipt comes from real responses; `python -m eval.check_receipt` re-checks it offline.
"""
import argparse
import json
import os
import platform
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx

from curator.clients import Clients, RemoteFailure
from eval import release_oracle as oracle

WORKSPACE = "retail"
VIEW = "copilot_views.v_net_by_region"
ANALYST, SOUTH, CURATOR, REVIEWER, STEWARD = "dev-analyst", "dev-south", "dev-curator", "dev-reviewer", "dev-steward"
NET = {"source": "curated.order_facts", "group_by": ["region"], "metrics": {"net_revenue": ["sum", "net_amount"]}}
GROSS = {"source": "curated.order_facts", "group_by": ["region"], "metrics": {"net_revenue": ["sum", "order_amount"]}}
QUESTION = "Net sales by region after refunds"


class Proof:
    def __init__(self, http: httpx.Client):
        self.clients = Clients(http)
        self.curator = os.environ["CURATOR_URL"]
        self.steps: list[dict] = []
        self.correlation = str(uuid4())

    def step(self, name: str, ok: bool, **evidence):
        self.steps.append({"step": name, "ok": bool(ok), "at": round(time.time(), 3), **evidence})
        print(f"{'PASS' if ok else 'FAIL'} {name}", flush=True)
        return ok

    def call(self, method, path, token, **kwargs):
        return self.clients.request(method, f"{self.curator}/v1/{path}", token, self.correlation, **kwargs)

    def refused(self, method, path, token, **kwargs):
        try:
            self.call(method, path, token, **kwargs)
        except RemoteFailure as failure:
            return failure.status, failure.code
        return None, None

    def policy(self):
        return self.call("GET", "releases/policy", REVIEWER, params={"workspace_id": WORKSPACE})

    def stage(self, definition, source):
        proposal = str(uuid4())
        self.clients.save(WORKSPACE, "proposals", proposal, {
            "type": "view", "key": "v_net_by_region", "status": "pending", "workspace_id": WORKSPACE,
            "source_run_id": self.correlation, "correlation_id": self.correlation, "source": source,
            "definition": definition}, self.correlation)
        return proposal

    def rehearse(self, proposal):
        return self.call("POST", f"proposals/{proposal}/rehearsals", STEWARD, json={
            "workspace_id": WORKSPACE, "attempt_id": str(uuid4()), "correlation_id": self.correlation})["data"]

    def decide(self, proposal, token, action, decision_id=None):
        return self.call("POST", f"proposals/{proposal}/decisions", token, json={
            "workspace_id": WORKSPACE, "decision_id": decision_id or str(uuid4()), "action": action,
            "correlation_id": self.correlation})

    def ask(self, token):
        request = str(uuid4())
        started = time.monotonic()
        body = self.clients.request("POST", f"{self.clients.chat}/v1/chat/{WORKSPACE}/ask", token, request, json={
            "question": QUESTION, "thread_id": request, "request_id": request})
        rows = (body.get("result") or {}).get("rows") or []
        observed, problem = oracle.observed_cents(rows, "net_revenue") if body.get("tool") == "query_v_net_by_region" else (None, "other_tool")
        return {"actor": token, "status": body.get("status"), "tool": body.get("tool"), "release": body.get("release"),
                "transport": body.get("transport"), "transport_trace": body.get("transport_trace"),
                "observed_cents": observed, "problem": problem, "latency_ms": round((time.monotonic() - started) * 1000),
                "correlation_id": body.get("correlation_id")}


def run(output: Path) -> int:
    started = time.monotonic()
    repository = oracle.load_seed("repository")
    with httpx.Client(timeout=180, trust_env=False) as http:
        proof = Proof(http)
        base = proof.policy()
        base_revision = base["active"][VIEW]
        proof.step("baseline_policy", VIEW in base["protected_views"], active=base_revision,
                   suite_sha256=base["suite_sha256"], policy_fingerprint=base["policy_fingerprint"],
                   generator=base["generator"])

        # 1. Direct activation without a release is refused by the backend itself.
        event_id = str(uuid4())
        try:
            proof.clients.refresh({"event_id": event_id, "workspace_id": WORKSPACE, "event_type": "fixture.view_published",
                                   "source_run_id": event_id, "correlation_id": proof.correlation, "object_id": VIEW,
                                   "definition": NET})
            direct = (200, None)
        except RemoteFailure as failure:
            direct = (failure.status, failure.code)
        proof.step("direct_activation_refused", direct == (403, "release_required"), observed=list(direct))

        # 2. Gross-as-net candidate: blocked by private rehearsal, approval refused, nothing activated.
        bad = proof.stage(GROSS, "judge-proof-gross")
        bad_rehearsal = proof.rehearse(bad)
        proof.step("gross_blocked_by_rehearsal", bad_rehearsal["status"] == "rehearsal_failed"
                   and (bad_rehearsal.get("blocked_reason") or "").startswith("R03: North is 40.00 higher"),
                   proposal_id=bad, blocked_reason=bad_rehearsal.get("blocked_reason"), rehearsal=bad_rehearsal.get("rehearsal"))
        refusal = proof.refused("POST", f"proposals/{bad}/decisions", REVIEWER, json={
            "workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve", "correlation_id": proof.correlation})
        proof.step("gross_approval_refused", refusal == (409, "rehearsal_required"), observed=list(refusal),
                   active_after=proof.policy()["active"][VIEW])

        # 3. Corrected candidate: passes both roles; the stager cannot approve; a different reviewer does.
        good = proof.stage(NET, "judge-proof-net")
        good_rehearsal = proof.rehearse(good)
        summary = good_rehearsal.get("rehearsal") or {}
        proof.step("net_rehearsal_passed", good_rehearsal["status"] == "ready_for_review"
                   and summary.get("passed_cases") == summary.get("total_cases") == 11,
                   proposal_id=good, rehearsal_id=good_rehearsal.get("rehearsal_id"), rehearsal=summary,
                   submitted_by=good_rehearsal.get("submitted_by"))
        self_approval = proof.refused("POST", f"proposals/{good}/decisions", STEWARD, json={
            "workspace_id": WORKSPACE, "decision_id": str(uuid4()), "action": "approve", "correlation_id": proof.correlation})
        proof.step("self_approval_refused", self_approval == (403, "separation_of_duties"), observed=list(self_approval))
        decision_id = str(uuid4())
        approved = proof.decide(good, REVIEWER, "approve", decision_id)["data"]
        active = proof.policy()["active"][VIEW]
        proof.step("approved_and_published", approved["status"] == "published" and active != base_revision,
                   decided_by=approved.get("decided_by"), active=active,
                   published_revision_fingerprint=approved.get("published_revision_fingerprint"),
                   artifact_verification=approved.get("artifact_verification"))
        replay = proof.decide(good, REVIEWER, "approve", decision_id)["data"]
        proof.step("approval_replay_idempotent", replay["status"] == "published" and proof.policy()["active"][VIEW] == active)

        # 4. Ordinary Ask (R12) for both roles, through the generated MCP server, served by this release.
        want_all, want_south = oracle.expected(repository), oracle.expected(repository, {"region": "South"})
        for token, want in ((ANALYST, want_all), (ANALYST, want_all), (SOUTH, want_south)):
            answer = proof.ask(token)
            ok = (answer["status"] == "success" and answer["observed_cents"] == want
                  and (answer["release"] or {}).get("proposal_id") == good and answer["transport"] == "synapse"
                  and any(item.get("generated_tool") == "call" and item.get("server") == "synapseiq_governed"
                          for item in answer["transport_trace"] or []))
            proof.step(f"ask_served_by_release_{token}", ok, expected_cents=want, **answer)

        # 5. Rollback restores the prior revision; Ask is no longer served by the release.
        rolled = proof.decide(good, REVIEWER, "rollback")["data"]
        after = proof.policy()["active"][VIEW]
        # Same content as the baseline (absent, or the same definition hash) at a newer record version.
        same_content = (after.startswith("absent") and base_revision.startswith("absent")) or \
            after.split(":")[1] == base_revision.split(":")[1]
        proof.step("rolled_back", rolled["status"] == "rolled_back" and same_content and after != active,
                   active_after=after, restored_correct=rolled.get("restored_correct"))
        post = proof.ask(ANALYST)
        proof.step("ask_after_rollback_not_from_release", (post["release"] or {}).get("proposal_id") != good,
                   tool=post["tool"], release=post["release"])

    receipt = {
        "receipt_version": 1, "kind": "synapseiq.protected_release", "workspace_id": WORKSPACE, "artifact": VIEW,
        "generated_at": round(time.time(), 3), "duration_ms": round((time.monotonic() - started) * 1000),
        "environment": {"profile": "fixture", "python": platform.python_version(), "platform": platform.system(),
                        "git_commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                        "dirty_paths": sorted(line[3:] for line in subprocess.run(
                            ["git", "status", "--porcelain"], capture_output=True, text=True).stdout.splitlines())},
        "suite": {"version": oracle.load_suite()["version"], "sha256": oracle.suite_sha256(),
                  "seeds": {name: oracle.seed_sha256(name) for name in sorted({c["seed"] for c in oracle.load_suite()["cases"]})}},
        "candidates": {"gross": oracle.sha256(GROSS), "net": oracle.sha256(NET)},
        "steps": proof.steps,
        "passed": all(step["ok"] for step in proof.steps),
    }
    receipt["receipt_sha256"] = oracle.sha256({k: v for k, v in receipt.items() if k != "receipt_sha256"})
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=1) + "\n")
    print(f"{sum(s['ok'] for s in proof.steps)}/{len(proof.steps)} steps passed; receipt {output}")
    return 0 if receipt["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(run(parser.parse_args().output))
