"""Protected-release edge cases against a live fixture stack: stale approval, newer release, rollbacks.

Run inside `python -m automation.dev --state NEW --port-base N --exec python -m automation.release_edges --output F`.
"""
import argparse
import json
from pathlib import Path

import httpx

from automation.judge_proof import NET, REVIEWER, VIEW, Proof
from eval import release_oracle as oracle


def run(output: Path) -> int:
    with httpx.Client(timeout=180, trust_env=False) as http:
        p = Proof(http)
        base = p.policy()["active"][VIEW]
        a, b = p.stage(NET, "edge-a"), p.stage(NET, "edge-b")
        ra, rb = p.rehearse(a), p.rehearse(b)
        p.step("both_rehearsed_against_same_base", ra["status"] == rb["status"] == "ready_for_review"
               and ra["rehearsal_base_revision"] == rb["rehearsal_base_revision"] == base, base=base)
        p.decide(a, REVIEWER, "approve")
        after_a = p.policy()["active"][VIEW]
        stale = p.refused("POST", f"proposals/{b}/decisions", REVIEWER, json={
            "workspace_id": "retail", "decision_id": "edge-b-1", "action": "approve", "correlation_id": p.correlation})
        status_b = p.clients.get("retail", "proposals", b, p.correlation)["data"]["status"]
        p.step("stale_rehearsal_refused", stale == (409, "rehearsal_stale") and status_b == "stale"
               and p.policy()["active"][VIEW] == after_a, observed=list(stale), status=status_b, active=after_a)
        rb2 = p.rehearse(b)
        p.step("re_rehearsed_against_new_base", rb2["status"] == "ready_for_review"
               and rb2["rehearsal_base_revision"] == after_a, base=rb2["rehearsal_base_revision"])
        published_b = p.decide(b, REVIEWER, "approve")["data"]
        after_b = p.policy()["active"][VIEW]
        p.step("newer_release_published", published_b["status"] == "published" and after_b != after_a, active=after_b)
        superseded = p.refused("POST", f"proposals/{a}/decisions", REVIEWER, json={
            "workspace_id": "retail", "decision_id": "edge-a-rb", "action": "rollback", "correlation_id": p.correlation})
        p.step("rollback_of_superseded_release_refused", superseded[0] == 409 and p.policy()["active"][VIEW] == after_b,
               observed=list(superseded))
        rolled = p.decide(b, REVIEWER, "rollback")["data"]
        restored = p.policy()["active"][VIEW]
        p.step("rollback_after_newer_release_restores_prior", rolled["status"] == "rolled_back"
               and restored.split(":")[1] == after_a.split(":")[1] and restored != after_b,
               restored=restored, prior=after_a)
        answer = p.ask("dev-south")
        p.step("south_answer_after_restore", answer["observed_cents"] == oracle.expected(
            oracle.load_seed("repository"), {"region": "South"}), observed_cents=answer["observed_cents"],
               tool=answer["tool"], transport=answer["transport"])
    output.write_text(json.dumps({"steps": p.steps, "passed": all(s["ok"] for s in p.steps)}, indent=1) + "\n")
    print(f"{sum(s['ok'] for s in p.steps)}/{len(p.steps)} edge steps passed")
    return 0 if all(s["ok"] for s in p.steps) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(run(parser.parse_args().output))
