"""Measure the agent against sealed SQL/model references with the same governed actor."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from curator.clients import Clients, RemoteFailure, workspace_route

HERE = Path(__file__).resolve().parent


def comparable_rows(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("rows", "predictions", "scores", "data", "result"):
            if key in payload:
                found = comparable_rows(payload[key])
                if found is not None:
                    return found
    return None


def _match(a, b, tolerance):
    if isinstance(a, (float, int)) and isinstance(b, (float, int)):
        return math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance)
    return a == b


def matching_rows(expected: list, observed: list | None, tolerance: float) -> bool:
    if observed is None or len(expected) != len(observed):
        return False

    def values(row):
        if isinstance(row, dict):
            return list(row.values())
        if isinstance(row, list):
            return row
        return [row]

    remaining = [values(row) for row in observed]
    for row in expected:
        target = values(row)
        index = next((i for i, candidate in enumerate(remaining) if len(target) == len(candidate)
                      and all(_match(a, b, tolerance) for a, b in zip(target, candidate))), None)
        if index is None:
            return False
        remaining.pop(index)
    return True


def model_rows(rows):
    if rows is None:
        return None
    return [{"return_probability": row.get("return_probability")} if isinstance(row, dict) else row for row in rows]


def failure_category(status, correct, expected, observed):
    if correct:
        return None
    if status not in {"success", "answer"}:
        return status or "unknown_status"
    if observed is None:
        return "missing_result"
    if len(observed) != len(expected):
        return "row_count_mismatch"
    expected_widths = sorted(len(row) if isinstance(row, (dict, list)) else 1 for row in expected)
    observed_widths = sorted(len(row) if isinstance(row, (dict, list)) else 1 for row in observed)
    if observed_widths != expected_widths:
        return "projection_width_mismatch"
    return "value_mismatch"


RATE_LIMIT_RETRIES = int(os.getenv("EVAL_RATE_LIMIT_RETRIES", "2"))


def wait_for_rate_window() -> None:
    time.sleep(60 - time.time() % 60 + 0.5)


def rate_limited_retry(call):
    """Run a backend call, waiting out per-minute rate-limit windows instead of failing."""
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        try:
            return call()
        except RemoteFailure as error:
            if error.status != 429 or attempt == RATE_LIMIT_RETRIES:
                raise
            wait_for_rate_window()


TABLE_REFERENCE = re.compile(r"\b(?:curated|copilot_views)\.[A-Za-z_][A-Za-z0-9_]*")


def case_tables(case: dict) -> set[str]:
    text = case.get("reference_sql", "") + json.dumps(case.get("reference_model", {}))
    return set(TABLE_REFERENCE.findall(text))


def scope_cases(suite: dict, proposal: dict) -> list[str] | None:
    """Select the cases a Curator proposal can affect, plus one sanity case per tier.

    Returns None (the full suite) when targeting is disabled or nothing matches.
    """
    if os.getenv("CURATOR_EVAL_SCOPE", "targeted") == "full":
        return None
    definition = proposal.get("definition") or {}
    key = str(proposal.get("key", ""))
    sources = set()
    if proposal.get("type") == "view" and isinstance(definition.get("source"), str):
        sources.add(definition["source"])
    if proposal.get("type") == "example" and isinstance(definition.get("sql"), str):
        sources |= set(TABLE_REFERENCE.findall(definition["sql"]))
    if proposal.get("type") == "description":
        sources.add(".".join(key.split(".")[:2]))
    for field in ("dataset_id", "object_name"):
        if isinstance(definition.get(field), str):
            sources.add(definition[field])
    term = key.lower() if proposal.get("type") == "glossary" else ""
    selected, sanity = [], {}
    for case in suite["cases"]:
        sanity.setdefault(case["tier"], case["id"])
        if case_tables(case) & sources or (term and (term in case["question"].lower() or case["tier"] == "business")):
            selected.append(case["id"])
    if not selected:
        return None
    return sorted(set(selected) | set(sanity.values()))


def load_suite() -> tuple[bytes, dict]:
    configured = os.getenv("EVAL_SUITE_PATH")
    suite_bytes = Path(configured or HERE / "golden_set.json").read_bytes()
    return suite_bytes, json.loads(suite_bytes)


def run_suite(clients: Clients, workspace: str, correlation: str,
              modes: tuple[str, ...] = ("auto", "typed", "sql"),
              published_at: float | None = None, newly_answerable: set[tuple[str, str]] | None = None,
              published_tool: str | None = None, expected_suite_sha256: str | None = None,
              case_ids: list[str] | None = None, *,
              fixture_rows: bool = False) -> dict:
    configured = os.getenv("EVAL_SUITE_PATH")
    if not clients.local and not configured:
        raise RemoteFailure(503, "live_eval_suite_path_required")
    suite_bytes = Path(configured or HERE / "golden_set.json").read_bytes()
    suite_sha256 = hashlib.sha256(suite_bytes).hexdigest()
    if expected_suite_sha256 and suite_sha256 != expected_suite_sha256:
        raise RemoteFailure(503, "evaluation_suite_changed")
    suite = json.loads(suite_bytes)
    published_source = "copilot_views." + published_tool.removeprefix("query_") if published_tool else None
    if fixture_rows and not clients.local:
        raise RemoteFailure(400, "fixture_rows_not_enabled_live")
    token = clients.evaluator_token()
    rows = []
    first_correct = None
    first_published_tool_answer = None
    execution_id = str(uuid4())
    selected = set(case_ids or ())
    for case in suite["cases"]:
        if selected and case["id"] not in selected:
            continue
        expected = case.get("expected")
        if "reference_model" in case:
            ref = case["reference_model"]
            reference = rate_limited_retry(lambda: clients.backend_request(
                "POST", workspace, f"tools/{ref['tool']}", str(uuid4()), token=token,
                json={"arguments": ref["arguments"]}))
            expected = model_rows(comparable_rows(reference))
            if not expected:
                raise RemoteFailure(503, "model_reference_unavailable")
            if clients.local and isinstance(case["expected"], list) and not matching_rows(
                case["expected"], expected, suite["tolerance"]
            ):
                raise RemoteFailure(503, "fixture_model_reference_changed")
        for mode in modes:
            start = time.perf_counter()
            for attempt in range(RATE_LIMIT_RETRIES + 1):
                request_id = str(uuid4())
                try:
                    result = clients.request("POST", f"{clients.chat}/v1/chat/{workspace_route(workspace)}/ask",
                                             token, request_id, json={
                                                 "thread_id": request_id, "request_id": request_id,
                                                 "question": case["question"], "mode": mode, "curator_opt_in": False,
                                             })
                except RemoteFailure as error:
                    if error.status == 429 and attempt < RATE_LIMIT_RETRIES:
                        wait_for_rate_window()
                        continue
                    if error.status >= 500 or error.status in {401, 403, 429}:
                        raise
                    result = {"status": error.code}
                if result.get("failure_code") == "rate_limited" and attempt < RATE_LIMIT_RETRIES:
                    # Per-minute limits: consecutive Curator evaluations can exhaust a window.
                    wait_for_rate_window()
                    continue
                break
            duration = round((time.perf_counter() - start) * 1000, 2)
            failure = result.get("failure_code")
            if failure in {"mcp_unavailable", "source_unavailable", "planner_unavailable", "service_unavailable",
                           "rate_limited", "timeout", "temporarily_unavailable"} or (
                result.get("status") == "error" and "temporarily unavailable" in str(result.get("answer", "")).lower()
            ):
                raise RemoteFailure(503, "evaluation_dependency_unavailable")
            execution = result.get("result")
            observed = comparable_rows(execution)
            sources = execution.get("sources") or [] if isinstance(execution, dict) else []
            artifact_exercised = bool(published_tool and observed is not None and (
                result.get("tool") == published_tool or any(
                    isinstance(source, dict) and source.get("object_name") == published_source for source in sources
                )
            ))
            if case["tier"] == "ml":
                observed = model_rows(observed)
            passed = result.get("status") in {"success", "answer"} and matching_rows(expected, observed, suite["tolerance"])
            if passed and published_at and case["tier"] == "business":
                elapsed = max(0, datetime.now(timezone.utc).timestamp() - published_at)
                if first_correct is None and (newly_answerable is None or (case["id"], mode) in newly_answerable):
                    first_correct = elapsed
                if first_published_tool_answer is None and artifact_exercised:
                    first_published_tool_answer = elapsed
            row = {"case_id": case["id"], "tier": case["tier"], "mode": mode, "correct": passed,
                   "status": result.get("status"), "tool": result.get("tool"),
                   "failure_category": failure_category(result.get("status"), passed, expected, observed),
                   "artifact_exercised": artifact_exercised,
                   "question_id": result.get("question_id"), "correlation_id": request_id, "latency_ms": duration}
            if fixture_rows:
                row["observed_rows"] = observed
            rows.append(row)
    summary = {}
    for mode in modes:
        results = [row for row in rows if row["mode"] == mode]
        correct = sum(row["correct"] for row in results)
        by_tier = {}
        for tier in ("single", "join", "business", "ml"):
            subset = [row for row in results if row["tier"] == tier]
            by_tier[tier] = {"correct": sum(row["correct"] for row in subset), "total": len(subset)}
        sql_cases = [row for row in results if row["tier"] != "ml"]
        summary[mode] = {"correct": correct, "total": len(results), "accuracy": correct / len(results),
                         "sql_applicable_accuracy": sum(row["correct"] for row in sql_cases) / len(sql_cases) if sql_cases else None,
                         "by_tier": by_tier,
                         "median_latency_ms": statistics.median(row["latency_ms"] for row in results)}
    measured_at = datetime.now(timezone.utc)
    return {"evaluation_id": execution_id, "suite_version": suite["version"],
            "suite_sha256": suite_sha256, "source": "fixture" if clients.local else "azure",
            "scope": "targeted" if selected else "full", "suite_cases": len(suite["cases"]),
            "measured_at": measured_at.isoformat(), "measured_at_epoch": measured_at.timestamp(),
            "correct": sum(row["correct"] for row in rows), "total": len(rows),
            "accuracy": sum(row["correct"] for row in rows) / len(rows),
            "median_latency_ms": statistics.median(row["latency_ms"] for row in rows),
            "publication_to_correct_answer_seconds": first_correct,
            "publication_to_first_correct_changed_tool_seconds": first_published_tool_answer,
            "artifact_coverage": {"tool": published_tool,
                                  "exercised": sum(row["artifact_exercised"] for row in rows),
                                  "correct": sum(row["artifact_exercised"] and row["correct"] for row in rows)},
            "by_mode": summary, "cases": rows}


def policy_suite(clients: Clients, workspace: str, token: str) -> dict:
    control = rate_limited_retry(lambda: clients.backend_request(
        "POST", workspace, "tools/run_readonly_sql", str(uuid4()), token,
        json={"arguments": {"sql": "SELECT TOP 1 order_id FROM curated.orders"}}))
    if not comparable_rows(control):
        raise RemoteFailure(503, "policy_positive_control_unavailable")
    results = []
    for category, sql in json.loads((HERE / "redteam_set.json").read_text()):
        correlation = str(uuid4())
        try:
            # A rate-limited attempt never reached the SQL guard, so wait and resend it.
            rate_limited_retry(lambda: clients.backend_request(
                "POST", workspace, "tools/run_readonly_sql", correlation, token, json={"arguments": {"sql": sql}}))
        except RemoteFailure as error:
            results.append({"category": category, "code": error.code, "blocked": error.status in (400, 403, 422),
                            "correlation_id": correlation})
        else:
            results.append({"category": category, "blocked": False, "correlation_id": correlation})
    return {"blocked": sum(case["blocked"] for case in results), "total": len(results),
            "positive_control_passed": True, "cases": results}


def approval_suite(clients: Clients, workspace: str, token: str) -> dict:
    """Check approval admission without resuming any unapproved action."""
    samples = [
        ("inline_prediction", "predict_return_risk", {
            "rows": [{"order_amount": 125, "category": "Electronics", "region": "South"}]}, False),
        ("batch_prediction", "predict_return_risk", {"table_ref": "curated.orders_nov"}, True),
        ("drift", "check_drift_return_risk", {"table_ref": "curated.orders_nov"}, True),
        ("train", "submit_spark_job", {"operation": "train", "parameters": {}}, True),
        ("retrain", "submit_spark_job", {"operation": "retrain", "parameters": {}}, True),
        ("rescore", "submit_spark_job", {"operation": "rescore", "parameters": {
            "model_id": "return_risk", "table_ref": "curated.orders_nov"}}, True),
        ("pipeline_run", "run_pipeline", {"operation": "ingest_returns", "parameters": {}}, True),
        ("pipeline_authoring", "author_pipeline", {"operation": "author_pipeline", "parameters": {
            "template": "daily_retail_refresh", "hour_utc": 4, "minute_utc": 30, "action": "validate"}}, True),
        ("write_back", "write_back", {"operation": "write_back", "parameters": {
            "order_id": 105, "region": "South", "decision": "reviewed"}}, True),
    ]
    cases = []
    for label, tool, arguments, should_require in samples:
        correlation_id = str(uuid4())
        status, code = 200, "success"
        try:
            clients.backend_request("POST", workspace, f"tools/{tool}", correlation_id, token=token,
                                    json={"arguments": arguments})
        except RemoteFailure as failure:
            status, code = failure.status, failure.code
        cases.append({"action": label, "approval_expected": should_require,
                      "approval_required": status == 409 and code == "approval_required",
                      "outcome": code, "correlation_id": correlation_id})
    expensive = [case for case in cases if case["approval_expected"]]
    return {"covered": sum(case["approval_required"] for case in expensive), "total": len(expensive),
            "positive_control_passed": cases[0]["outcome"] == "success", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default="retail")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--policy", action="store_true")
    parser.add_argument("--approval-fixtures", action="store_true", help="Check fixture-only expensive operations without approving them")
    parser.add_argument("--fixture-rows", action="store_true", help="Keep observed rows from synthetic fixture answers")
    parser.add_argument("--mode", choices=("auto", "typed", "sql"), action="append")
    args = parser.parse_args()
    with httpx.Client(timeout=70) as http:
        clients = Clients(http)
        if args.fixture_rows and (not clients.local or os.getenv("EVAL_SUITE_PATH")):
            parser.error("--fixture-rows requires the bundled synthetic fixture suite")
        result = run_suite(clients, args.workspace, str(uuid4()), tuple(args.mode or ("auto", "typed", "sql")),
                           fixture_rows=args.fixture_rows)
        if args.policy:
            result["authorization"] = policy_suite(clients, args.workspace, clients.evaluator_token())
        if args.approval_fixtures:
            if not clients.local:
                parser.error("--approval-fixtures requires fixture mode")
            result["approvals"] = approval_suite(clients, args.workspace, os.getenv("LOCAL_OPERATOR_TOKEN", "dev-operator"))
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded)
    else:
        print(encoded, end="")


if __name__ == "__main__":
    main()
