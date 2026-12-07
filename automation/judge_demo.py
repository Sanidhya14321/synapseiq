"""Verify the normal Ask Synapse path against source rows and its generated MCP trace."""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx

from automation.fixture_catalog import backend_url, change_catalog

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "Show return_id, region and refund_amount from curated.returns_nov"
ASK_PATH = "/v1/chat/retail/ask"
CATALOG_PATH = "/v1/workspaces/retail/tools"
RETURNS_PATH = f"{CATALOG_PATH}/query_returns_nov"


def ask(client, actor, question, thread):
    correlation = str(uuid4())
    headers = {"X-Correlation-ID": correlation}
    if actor:
        headers["Authorization"] = f"Bearer {actor}"
    return client.post(os.environ["SYNAPSEIQ_CHAT_URL"] + ASK_PATH, headers=headers,
                       json={"question": question, "thread_id": thread, "request_id": correlation})


def expected_returns():
    """Join source orders and returns independently of the agent, catalog and query tool."""
    source = json.loads((ROOT / "eval/fixtures/retail_seed.json").read_text())
    regions = {row["order_id"]: row["region"] for row in source["orders"]
               if row["order_date"].startswith("2026-11-")}
    return {row["return_id"]: (regions[row["order_id"]], Decimal(str(row["refund_amount"])))
            for row in source["returns"] if row["order_id"] in regions}


def verified_answer(turn, expected, actor, event):
    result = turn["result"]
    if turn["status"] != "success" or turn["tool"] != "query_returns_nov" or not result:
        raise RuntimeError(f"Ask Synapse could not query November returns for {actor}: {turn['status']}.")
    rows = result["rows"]
    actual = {row["return_id"]: (row["region"], Decimal(str(row["refund_amount"]))) for row in rows}
    if result["actor"] != actor or len(rows) != len(expected) or actual != expected:
        raise RuntimeError(f"Returns for {actor} differ from the source rows.")
    if result["source_run_id"] != event or result["dataset_id"] != "curated.returns_nov":
        raise RuntimeError(f"Returns for {actor} did not trace back to the published dataset.")
    return {
        "actor": actor, "rows": rows, "row_count": len(rows),
        "refund_total": str(sum(amount for _, amount in actual.values())),
        "regions": sorted({region for region, _ in actual.values()}), "dataset_id": result["dataset_id"],
        "source_run_id": result["source_run_id"], "correlation_id": turn["correlation_id"],
        "question_id": turn["question_id"], "sql": result["sql"],
    }


def transport_trace(log, correlation):
    """Read lines written by the generated connector's actual HTTP request adapter."""
    matches = []
    for line in log.splitlines():
        _, marker, trace = line.partition("synapse_generated ")
        if marker and f"correlation_id={correlation} " in trace:
            parts = dict(field.split("=", 1) for field in trace.split())
            matches.append({"server": parts["server"], "method": parts["method"],
                            "path": parts["path"], "status": int(parts["status"])})
    return matches


def verify_trace(log, turn, execution=None):
    trace = transport_trace(log, turn["correlation_id"])
    if not trace or {item["server"] for item in trace} != {"synapseiq_governed"}:
        raise RuntimeError("The Ask Synapse turn did not reach the sponsor-generated MCP server.")
    calls = {(item["method"], item["path"], item["status"]) for item in trace}
    if ("GET", CATALOG_PATH, 200) not in calls:
        raise RuntimeError("The generated discovery route was not called.")
    posts = {item for item in calls if item[0] == "POST"}
    if posts != ({("POST", *execution)} if execution else set()):
        raise RuntimeError(f"Unexpected generated execution calls: {posts}.")
    return trace


def run(output):
    thread = str(uuid4())
    expected = expected_returns()
    with httpx.Client(timeout=25, trust_env=False) as http:
        profile = http.get(f"{backend_url()}/health").raise_for_status().json()
        if profile.get("profile") != "fixture":
            raise RuntimeError("This walkthrough requires an isolated fixture stack.")

        anonymous = ask(http, None, QUESTION, thread)
        if anonymous.status_code != 401:
            raise RuntimeError("Ask Synapse did not reject an unauthenticated request.")
        before = ask(http, "dev-analyst", QUESTION, thread).raise_for_status().json()
        if before["status"] != "clarification" or before["result"]:
            raise RuntimeError("November returns are already published. Use a fresh fixture state.")

        started = perf_counter()
        publication = change_catalog("publish", "returns_nov")
        analyst = ask(http, "dev-analyst", QUESTION, thread).raise_for_status().json()
        full = verified_answer(analyst, expected, "dev-analyst", publication)
        elapsed = round(perf_counter() - started, 3)
        south = ask(http, "dev-south", QUESTION, thread).raise_for_status().json()
        scoped = verified_answer(south, {key: row for key, row in expected.items() if row[0] == "South"},
                                 "dev-south", publication)

        removal = change_catalog("remove", "returns_nov")
        removed = ask(http, "dev-analyst", QUESTION, thread).raise_for_status().json()
        if removed["status"] != "clarification" or removed["result"]:
            raise RuntimeError("The same conversation still returned the withdrawn dataset.")

        review_thread = str(uuid4())
        gated = ask(http, "dev-reviewer", "Draft a daily retail refresh pipeline at 08:30 IST",
                    review_thread).raise_for_status().json()
        if gated["status"] != "approval_required" or gated["tool"] != "author_pipeline":
            raise RuntimeError("The generated connector did not preserve the approval gate.")
        approval = gated["approval"]["approval_id"]
        decision = http.post(f"{os.environ['SYNAPSEIQ_CHAT_URL']}/v1/chat/retail/approvals/{approval}",
                             headers={"Authorization": "Bearer dev-reviewer"},
                             json={"thread_id": review_thread, "decision": "declined"}).raise_for_status().json()
        if decision["status"] != "declined":
            raise RuntimeError("The fixture reviewer did not decline the pending operation.")

    log = output.with_name("chat.log").read_text()
    receipt = {
        "environment": "synthetic_fixture", "entry_point": f"POST {ASK_PATH}", "question": QUESTION,
        "generator": "2nd Brain Labs Synapse CLI 0.1.9 (local Auto)", "unauthenticated_status": 401,
        "generated_source_sha256": sha256((ROOT / "agent/synapse_auto_server.py").read_bytes()).hexdigest(),
        "publication_event": publication, "removal_event": removal,
        "before_publication": {"status": before["status"], "correlation_id": before["correlation_id"],
                               "trace": verify_trace(log, before)},
        "analyst": {**full, "trace": verify_trace(log, analyst, (RETURNS_PATH, 200))},
        "south_analyst": {**scoped, "trace": verify_trace(log, south, (RETURNS_PATH, 200))},
        "after_withdrawal": {"status": removed["status"], "correlation_id": removed["correlation_id"],
                             "trace": verify_trace(log, removed)},
        "approval": {"approval_id": approval, "status": decision["status"], "correlation_id": gated["correlation_id"],
                     "trace": verify_trace(log, gated, (f"{CATALOG_PATH}/author_pipeline", 409))},
        "publish_to_verified_answer_seconds": elapsed,
    }
    output.write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"Ask Synapse: {QUESTION}")
    print("Generated MCP server synapseiq_governed handled discovery and execution.")
    print(f"Retail analyst: {full['row_count']} returns, {full['refund_total']} total refunds.")
    print(f"South analyst: {scoped['row_count']} returns, {scoped['refund_total']} total refunds.")
    print("After withdrawal: the same conversation needs clarification and executes no query.")
    print("Pipeline draft: the generated connector returned HTTP 409 and the reviewer declined.")
    print(f"Verified receipt: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Write a JSON receipt next to the fixture chat log.")
    run(parser.parse_args().output)
