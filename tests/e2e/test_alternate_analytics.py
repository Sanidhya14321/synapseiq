"""Use independent phrasings and derive the oracle directly from private synthetic rows."""
import json
import os
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

import httpx

from curator.clients import Clients
from eval.run_eval import comparable_rows, matching_rows


ROOT = Path(__file__).resolve().parents[2]
MODES = ("auto", "typed", "sql")


def reference_cases():
    fixture = json.loads((ROOT / "eval/fixtures/retail_seed.json").read_text())
    orders = {row["order_id"]: row for row in fixture["orders"]}
    segments = {row["customer_id"]: row["segment"] for row in fixture["customers"]}
    expenses = defaultdict(float)
    counts = defaultdict(int)
    refunded_by_region = defaultdict(float)
    net = defaultdict(float)
    for order in orders.values():
        net[order["region"]] += order["order_amount"]
    for refund in fixture["returns"]:
        order = orders[refund["order_id"]]
        expenses[segments[order["customer_id"]]] += refund["refund_amount"]
        counts[order["region"]] += 1
        refunded_by_region[order["region"]] += refund["refund_amount"]
        net[order["region"]] -= refund["refund_amount"]

    def groups(values):
        return [[key, value] for key, value in sorted(values.items())]

    return (
        ("alternate-max", "What is the maximum order amount in the Home category?",
         [[max(row["order_amount"] for row in orders.values() if row["category"] == "Home")]], False),
        ("alternate-refunds", "For each customer segment, report the total refund amount.", groups(expenses), False),
        ("alternate-events", "Count return events by region.", groups(counts), False),
        ("alternate-projection", "List the first 4 order IDs and customer segments, sorted by order ID.",
         [[order_id, segments[orders[order_id]["customer_id"]]] for order_id in sorted(orders)[:4]], True),
        ("alternate-business", "Give net income per region.", groups(net), False),
        ("alternate-superlative", "What is the biggest order amount for Home?",
         [[max(row["order_amount"] for row in orders.values() if row["category"] == "Home")]], False),
        ("alternate-spelled-limit", "Show the first six order IDs and customer segments, sorted by order ID.",
         [[order_id, segments[orders[order_id]["customer_id"]]] for order_id in sorted(orders)[:6]], True),
        ("alternate-order-dimension", "Give the total refunds by the originating order's region.",
         groups(refunded_by_region), False),
    )


def test_independent_analytics_phrasings_against_raw_synthetic_data():
    checks = []
    with httpx.Client(timeout=90, trust_env=False) as http:
        clients = Clients(http)
        assert clients.local
        for case_id, wording, expected, ordered in reference_cases():
            for mode in MODES:
                request_id = str(uuid4())
                result = clients.request("POST", f"{clients.chat}/v1/chat/retail/ask",
                                         clients.evaluator_token(), request_id, json={
                                             "question": wording, "mode": mode, "request_id": request_id,
                                             "thread_id": request_id, "curator_opt_in": False,
                                         })
                rows = comparable_rows(result.get("result"))
                if rows is not None and ordered:
                    values = [list(row.values()) if isinstance(row, dict) else row for row in rows]
                    matches = len(values) == len(expected) and all(
                        matching_rows([target], [actual], 0.0001)
                        for target, actual in zip(expected, values, strict=True)
                    )
                else:
                    matches = matching_rows(expected, rows, 0.0001)
                checks.append({"case_id": case_id, "mode": mode, "matched": result.get("status") == "success" and matches,
                               "status": result.get("status"), "tool": result.get("tool"),
                               "expected_rows": expected, "observed_rows": rows, "correlation_id": request_id})
    if output := os.getenv("SYNAPSEIQ_ALTERNATE_EVIDENCE_PATH"):
        Path(output).write_text(json.dumps({"source": "fixture", "cases": checks}, indent=2) + "\n")
    assert all(check["matched"] for check in checks), [
        (check["case_id"], check["mode"], check["status"], check["tool"]) for check in checks if not check["matched"]
    ]
