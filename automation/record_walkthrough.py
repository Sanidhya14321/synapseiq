"""Record real runs for the public walkthrough page (docs/judge/runs.json), through the Synapse-generated server.

  make dev &   then   .venv/chat/bin/python -m automation.record_walkthrough

Every entry is a live response from the fixture stack via `agent/synapse_auto_server.py` (transport "synapse"),
with the generated-server calls it made. Nothing is edited after capture.
"""
import asyncio
import json
import os
import time
from pathlib import Path
from uuid import uuid4

import httpx

from agent.gateway import Gateway, ServiceError
from agent.synapse_connector import TRACE

ROOT = Path(__file__).resolve().parents[1]
BACKEND = os.environ.get("SYNAPSEIQ_TEST_BACKEND_URL", "http://127.0.0.1:8000")
QUERY = {"metrics": [{"op": "sum", "column": "net_amount", "alias": "net_revenue"}], "group_by": ["region"]}


async def run(gateway, token, label, action):
    actor = await gateway.actor(token, "retail")
    trace = []
    TRACE.set(trace)
    started = time.time()
    try:
        body, status = await action(actor), "ok"
    except ServiceError as exc:
        body = {"error": {"code": exc.code, "message": exc.message}}
        status = "paused for approval" if exc.code == "approval_required" else f"refused ({exc.status})"
    return {"title": label, "caller": token.removeprefix("dev-"), "status": status,
            "ms": round((time.time() - started) * 1000), "response": body,
            "synapse_calls": [{k: v for k, v in t.items() if k in ("generated_tool", "target_tool", "status")}
                              for t in trace]}


async def main():
    async with httpx.AsyncClient(trust_env=False, timeout=30) as http:
        g = Gateway(http, BACKEND, None, transport="synapse")
        cid = lambda: str(uuid4())
        query = lambda a: g.execute(a, "query_order_facts", QUERY, cid(), cid())
        runs = [
            await run(g, "dev-analyst", "Net revenue by region, as an analyst who may see every region", query),
            await run(g, "dev-south", "The same question as an analyst limited to the South region", query),
            await run(g, "dev-south", "\"What can I see?\" answered by my_access (added with synapse build --discover)",
                      lambda a: g.access(a, cid())),
            await run(g, "dev-analyst", "A personal column is refused, never returned",
                      lambda a: g.execute(a, "query_customers", {"columns": ["email"]}, cid(), cid())),
            await run(g, "dev-analyst", "Raw SQL that writes is refused by the SQL guard",
                      lambda a: g.execute(a, "run_readonly_sql", {"sql": "DROP TABLE curated.orders"}, cid(), cid())),
            await run(g, "dev-analyst", "An analyst may not run model jobs at all",
                      lambda a: g.execute(a, "check_drift_return_risk", {"table_ref": "curated.order_facts"}, cid(), cid())),
            await run(g, "dev-operator", "An operator may request one, and it pauses for a human approval",
                      lambda a: g.execute(a, "check_drift_return_risk", {"table_ref": "curated.order_facts"}, cid(), cid())),
        ]
    out = ROOT / "docs/judge/runs.json"
    out.write_text(json.dumps({"recorded_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
                               "server": "synapseiq_governed (Synapse CLI 0.1.9, local Auto)", "runs": runs},
                              indent=1, default=str))
    for r in runs:
        print(r["status"], "|", r["title"], "|", [c["generated_tool"] for c in r["synapse_calls"]])


if __name__ == "__main__":
    asyncio.run(main())
