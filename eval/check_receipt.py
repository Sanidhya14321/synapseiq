"""Offline check of a protected-release receipt (no network, no stack, no credentials).

Usage: python -m eval.check_receipt path/to/receipt.json
Verifies the receipt hash, that the frozen suite and seeds are the ones in this checkout, that every
rehearsal case's expected cents equal the independent oracle's, that pass/fail verdicts follow from
expected vs observed, and that each story step's claim is supported by its recorded evidence.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from eval import release_oracle as oracle

REQUIRED_STEPS = ["baseline_policy", "direct_activation_refused", "gross_blocked_by_rehearsal",
                  "gross_approval_refused", "net_rehearsal_passed", "self_approval_refused",
                  "approved_and_published", "approval_replay_idempotent", "ask_served_by_release_dev-analyst",
                  "ask_served_by_release_dev-south", "rolled_back", "ask_after_rollback_not_from_release"]


def check(receipt: dict) -> list[str]:
    problems = []
    body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    if oracle.sha256(body) != receipt.get("receipt_sha256"):
        problems.append("receipt hash does not match its content")
    suite = oracle.load_suite()
    if receipt["suite"]["sha256"] != oracle.suite_sha256():
        problems.append("suite digest differs from eval/release/suite.json in this checkout")
    for seed, digest in receipt["suite"]["seeds"].items():
        if oracle.seed_sha256(seed) != digest:
            problems.append(f"seed {seed} differs from this checkout")
    steps = {step["step"]: step for step in receipt["steps"]}
    for name in REQUIRED_STEPS:
        if name not in steps:
            problems.append(f"missing step {name}")
        elif not steps[name]["ok"]:
            problems.append(f"step {name} failed")
    cases = {case["id"]: case for case in suite["cases"]}
    for name, must_pass in (("gross_blocked_by_rehearsal", False), ("net_rehearsal_passed", True)):
        rehearsal = (steps.get(name) or {}).get("rehearsal") or {}
        if rehearsal.get("suite_sha256") != oracle.suite_sha256():
            problems.append(f"{name}: rehearsal used another suite")
        for row in rehearsal.get("cases", []):
            case = cases[row["case_id"]]
            want = oracle.expected(oracle.load_seed(case["seed"]), suite["roles"][case["role"]]["row_scopes"])
            if row["expected_cents"] != want:
                problems.append(f"{name} {row['case_id']}: expected cents disagree with the oracle")
            verdict = row["observed_cents"] == want if case["expect"] == "rows" else row["observed_cents"] == {}
            if bool(row["correct"]) != bool(verdict):
                problems.append(f"{name} {row['case_id']}: verdict does not follow from observed rows")
        if must_pass and (rehearsal.get("passed_cases") != rehearsal.get("total_cases")
                          or len(rehearsal.get("cases", [])) != rehearsal.get("total_cases")):
            problems.append(f"{name}: not every case passed")
        if not must_pass and not any(not row["correct"] for row in rehearsal.get("cases", [])):
            problems.append(f"{name}: no failing case recorded")
    repository = oracle.load_seed("repository")
    for name, scopes in (("ask_served_by_release_dev-analyst", {}), ("ask_served_by_release_dev-south", {"region": "South"})):
        step = steps.get(name) or {}
        if step.get("observed_cents") != oracle.expected(repository, scopes):
            problems.append(f"{name}: observed rows disagree with the oracle")
        trace = step.get("transport_trace") or []
        if not any(item.get("server") == "synapseiq_governed" and item.get("generated_tool") == "call" for item in trace):
            problems.append(f"{name}: no generated-server call in the trace")
    published = (steps.get("approved_and_published") or {})
    rehearsed = (steps.get("net_rehearsal_passed") or {})
    if published.get("decided_by") and published.get("decided_by") == rehearsed.get("submitted_by"):
        problems.append("the approving reviewer staged the candidate")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m eval.check_receipt RECEIPT.json")
        return 2
    receipt = json.loads(Path(argv[1]).read_text())
    problems = check(receipt)
    for problem in problems:
        print("FAIL", problem)
    print("receipt verified offline" if not problems else f"{len(problems)} problem(s)")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
