"""Small internal functions behind one governed answer, for Synapse Custom mode to compose into one MCP tool.

An agent with only the generic tools has to chain five calls itself: list tools, pick one and its arguments,
run it, check the result, and write down where it came from. Each step is a place to go wrong (a wrong tool,
an invalid argument, an unverified number). `automation/build_composed_tool.sh` asks Synapse Custom mode to
compose these functions into one tool, `governed_answer(question, workspace)`, written to
`composed/governed_answer_server.py`. `eval/one_vs_many.py` measures the agent with that one tool against the
same functions exposed separately.

Every function calls the governed backend under the caller's own token (SYNAPSEIQ_TOKEN), so role, row scope,
PII and budgets are enforced exactly as on every other path. Nothing here writes data: actions that change data
stop at `approval_required` and must be approved by a person in the web UI.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

import httpx

import asyncio
from concurrent.futures import ThreadPoolExecutor

from agent.planner import make_planner
from agent.verifier import result_contract, verify_contract


def _client() -> httpx.Client:
    token = os.environ.get("SYNAPSEIQ_TOKEN", "")
    return httpx.Client(base_url=os.environ.get("SYNAPSEIQ_BACKEND_URL", "http://127.0.0.1:8000"), timeout=60,
                        trust_env=False, headers={"Authorization": f"Bearer {token}"} if token else {})


def list_governed_tools(workspace: str) -> list[dict]:
    """List the governed tools (tables, views, models) the caller may use in a workspace."""
    with _client() as http:
        response = http.get(f"/v1/workspaces/{workspace}/tools")
        response.raise_for_status()
        return response.json()["tools"]


def plan_question(question: str, tools: list[dict]) -> dict:
    """Choose one tool and schema-valid arguments for a plain-English question (the chat's own planner), or say
    what is ambiguous."""
    work = lambda: asyncio.run(make_planner(demo=True).plan(question, tools, {"_discovered_tools": tools}, [], None))
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        plan = work()
    else:  # called inside an MCP server's event loop: plan on a separate thread
        with ThreadPoolExecutor(1) as pool:
            plan = pool.submit(work).result()
    if plan.tool is None:
        return {"tool": None, "clarify": plan.clarify or "Name the table and the measure to use."}
    return {"tool": plan.tool, "arguments": plan.arguments}


def run_governed_tool(workspace: str, tool: str, arguments: dict) -> dict:
    """Run one governed tool under the caller's policy; actions that change data return approval_required."""
    with _client() as http:
        response = http.post(f"/v1/workspaces/{workspace}/tools/{tool}", json={"arguments": arguments})
        body = response.json()
        if response.status_code >= 400:
            return {"error": body.get("error", {"code": "failed", "message": response.text})}
        return body


def verify_result(workspace: str, tool: str, arguments: dict, tools: list[dict], result: dict) -> str:
    """Check the result against the plan's contract: sources, columns, grain, order and numbers. Returns ok or a reason."""
    meta = next((t.get("meta") or t.get("_meta") or {} for t in tools if t["name"] == tool), {})
    problem = verify_contract(result, result_contract(tool, arguments, meta), result.get("workspace_id", workspace),
                              result.get("actor"), result.get("correlation_id"))
    return "ok" if problem in ("", "empty") else problem


def answer_receipt(question: str, workspace: str, tool: str, arguments: dict, result: dict) -> dict:
    """A receipt naming the question, tool, arguments, policy applied and a digest of the rows returned."""
    rows = result.get("rows", [])
    return {"question": question, "workspace": workspace, "tool": tool, "arguments": arguments,
            "rows": len(rows), "policy": result.get("policy"), "at": int(time.time()),
            "digest": hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()[:16]}


ACTION = re.compile(r"^\s*(please\s+)?(retrain|train|submit|run the job|delete|update|insert|drop|approve|refund|cancel|"
                    r"change|set|create|send|publish)\b", re.I)


def is_read(tool: dict) -> bool:
    """Read-only tools: table reads, schema descriptions and read-only SQL. Jobs and model actions are excluded."""
    return tool["name"].startswith(("query_", "describe_")) or tool["name"] == "run_readonly_sql"


def is_action(question: str) -> bool:
    """True when the question asks to change something (retrain, submit, delete, approve, ...) rather than read.
    Whole words only, so "which orders were updated" is a read."""
    return bool(ACTION.search(question))


def governed_answer(question: str, workspace: str) -> dict:
    """Answer one business question from governed data: plan, run under the caller's policy, verify and return
    rows with a receipt. Returns a clarification instead of guessing, and approval_required for any change."""
    if is_action(question):
        return {"status": "action_not_supported",
                "message": "This tool only reads. Ask for the action in SynapseIQ, where a reviewer approves it."}
    tools = [tool for tool in list_governed_tools(workspace) if is_read(tool)]
    plan = plan_question(question, tools)
    if not plan["tool"]:
        return {"status": "clarification", "message": plan["clarify"]}
    result = run_governed_tool(workspace, plan["tool"], plan["arguments"])
    if "error" in result:
        code = result["error"].get("code")
        return {"status": "approval_required" if code == "approval_required" else "refused", "error": result["error"]}
    check = verify_result(workspace, plan["tool"], plan["arguments"], tools, result)
    if check != "ok":
        return {"status": "unverified", "reason": check}
    return {"status": "answered", "rows": result.get("rows", [])[:50],
            "receipt": answer_receipt(question, workspace, plan["tool"], plan["arguments"], result)}
