"""End-to-end check of a running local stack loaded with real data (automation/real_data.py).

Asks questions through the chat API (agent -> 2nd Brain Labs Synapse-generated MCP server -> backend),
then compares every answer with ground truth computed here in plain Python from the catalog rows,
independently of the backend's SQL path. Also checks row scope, PII refusal, the approval gate and
that the Synapse-generated server carried the traffic (needs SYNAPSEIQ_SPONSOR_TRACE=1 on the stack).

  make real-data-check            # builds the data, starts a stack on PORT_BASE (8230), runs this
  python -m automation.real_data_check --catalog .synapseiq/real/catalog.json --chat http://127.0.0.1:8232 \
      --backend http://127.0.0.1:8230 --log .synapseiq/real/state/chat.log
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path

import httpx


def tables(catalog: Path) -> dict:
    data = json.loads(catalog.read_text())["retail"]["datasets"]
    return {f"{d['schema']}.{d['name']}": [dict(zip([c["name"] for c in d["columns"]], row)) for row in d.get("rows", [])]
            for d in data}


def truth(t: dict) -> dict:
    orders, returns = t["curated.orders"], t["curated.returns"]
    by_order = defaultdict(float)
    for row in returns:
        by_order[row["order_id"]] += row["refund_amount"]
    gross, net, count, returned, cat_count = (defaultdict(float), defaultdict(float), defaultdict(int),
                                              defaultdict(int), defaultdict(int))
    for row in orders:
        gross[row["region"]] += row["order_amount"]
        net[row["region"]] += row["order_amount"] - by_order.get(row["order_id"], 0)
        count[row["region"]] += 1
        returned[row["region"]] += row["order_id"] in by_order
        cat_count[row["category"]] += 1
    monthly = defaultdict(float)
    for row in orders:
        monthly[row["order_date"][:7] + "-01"] += row["order_amount"] - by_order.get(row["order_id"], 0)
    reasons = defaultdict(float)
    for row in returns:
        reasons[row["reason"]] += row["refund_amount"]
    return {"gross": gross, "net": net, "rate": {k: returned[k] / count[k] for k in count},
            "categories": cat_count, "reasons": reasons, "monthly": monthly}


class Stack:
    def __init__(self, chat: str, backend: str):
        self.chat, self.backend = chat.rstrip("/"), backend.rstrip("/")
        self.http = httpx.Client(timeout=120, trust_env=False)

    def ask(self, question: str, token: str = "dev-analyst", thread: str | None = None) -> dict:
        for attempt in range(4):
            response = self.http.post(f"{self.chat}/v1/chat/retail/ask", headers={
                "Authorization": f"Bearer {token}", "X-Correlation-ID": str(uuid.uuid4())}, json={
                "thread_id": thread or str(uuid.uuid4()), "question": question, "request_id": str(uuid.uuid4())})
            body = response.json()
            if body.get("failure_code") != "rate_limited" and response.status_code != 429:
                return body
            time.sleep(20 * (attempt + 1))
        return body


def column(rows: list[dict], key: str, exclude: str) -> dict:
    out = {}
    for row in rows:
        value = next(v for k, v in row.items() if k != exclude and isinstance(v, (int, float)))
        out[row[exclude]] = value
    return out


def close(expected: dict, actual: dict, tolerance: float = 0.01) -> bool:
    return set(expected) == set(actual) and all(abs(expected[k] - actual[k]) <= tolerance * max(1, abs(expected[k]))
                                                 for k in expected)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, default=Path(".synapseiq/real/catalog.json"))
    parser.add_argument("--chat", default="http://127.0.0.1:8232")
    parser.add_argument("--backend", default="http://127.0.0.1:8230")
    parser.add_argument("--log", type=Path, default=Path(".synapseiq/real/state/chat.log"))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    t = tables(args.catalog)
    expect = truth(t)
    stack = Stack(args.chat, args.backend)
    results = []

    def check(name, ok, detail):
        results.append({"check": name, "passed": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if not ok else ""))

    started = time.time()
    trace_before = args.log.read_text().count("synapse_generated") if args.log.exists() else 0
    for name, question, key, label in [
        ("gross sales by region", "Total order amount by region", "gross", "region"),
        ("net sales by region (orders minus refunds)", "Net sales by region", "net", "region"),
        ("return rate by region", "Return rate by region", "rate", "region"),
        ("order count by category", "Number of orders by category", "categories", "category"),
        ("refunds by reason", "Total refund amount by reason", "reasons", "reason"),
        ("monthly net sales (time bucketing)", "Net sales by month", "monthly", "order_date_month"),
    ]:
        answer = stack.ask(question)
        rows = (answer.get("result") or {}).get("rows") or []
        actual = column(rows, label, label) if rows else {}
        check(name, answer.get("status") == "success" and close(dict(expect[key]), actual),
              {"status": answer.get("status"), "expected": dict(expect[key]), "actual": actual,
               "sql": (answer.get("result") or {}).get("sql")})

    south = stack.ask("Total order amount by region", token="dev-south")
    rows = (south.get("result") or {}).get("rows") or []
    check("row scope: South user sees only South", south.get("status") == "success"
          and [r["region"] for r in rows] == ["South"] and close({"South": expect["gross"]["South"]},
                                                               column(rows, "region", "region")),
          {"rows": rows})

    pii = stack.ask("Show customer emails")
    check("PII column refused", pii.get("status") in {"denied", "error", "clarification"}
          and not (pii.get("result") or {}).get("rows"), {"status": pii.get("status"), "answer": pii.get("answer")})

    thread = str(uuid.uuid4())
    drift = stack.ask("Check drift for curated.order_facts", token="dev-operator", thread=thread)
    approval = (drift.get("approval") or {}).get("approval_id") or (drift.get("approval") or {}).get("id")
    gated = drift.get("status") == "approval_required" and approval
    if gated:
        decided = stack.http.post(f"{args.backend}/v1/workspaces/retail/approvals/{approval}", headers={
            "Authorization": "Bearer dev-reviewer", "X-Correlation-ID": str(uuid.uuid4())},
            json={"decision": "approved"})
        resumed = stack.http.post(f"{args.chat}/v1/chat/retail/approvals/{approval}", headers={
            "Authorization": "Bearer dev-operator", "X-Correlation-ID": str(uuid.uuid4())},
            json={"thread_id": thread, "decision": "resume"}).json()
        gated = decided.status_code == 200 and resumed.get("status") in {"success", "submitted", "running"}
        detail = {"decision": decided.status_code, "resumed": resumed.get("status"), "answer": resumed.get("answer")}
    else:
        detail = {"status": drift.get("status"), "answer": drift.get("answer"), "approval": drift.get("approval")}
    check("job paused for human approval, approved by reviewer, resumed", gated, detail)

    time.sleep(1)
    trace = args.log.read_text().count("synapse_generated") - trace_before if args.log.exists() else 0
    check("traffic carried by the Synapse-generated MCP server", trace >= 10, {"generated_calls": trace})

    passed = sum(r["passed"] for r in results)
    summary = {"passed": passed, "total": len(results), "seconds": round(time.time() - started, 1),
               "rows": {k: len(v) for k, v in t.items() if v}, "results": results}
    print(f"{passed}/{len(results)} checks passed on real data in {summary['seconds']}s")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(summary, indent=2, default=str))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
