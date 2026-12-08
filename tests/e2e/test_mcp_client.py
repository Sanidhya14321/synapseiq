"""A real MCP client drives the 2nd Brain Labs Synapse-generated server over stdio with a personal access token.

Needs a running fixture stack (`make dev`); SYNAPSEIQ_BACKEND_URL points at its backend.
"""
import json
import os
import sys
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BACKEND = os.environ.get("SYNAPSEIQ_BACKEND_URL") or os.environ.get("BACKEND_URL", "http://127.0.0.1:8000")
REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.environ.get("SYNAPSEIQ_RUN_MCP_CLIENT") != "1", reason="needs a running stack")


def mint(owner: str) -> tuple[str, str]:
    made = httpx.post(f"{BACKEND}/v1/tokens", json={"name": "pytest MCP client", "days": 1},
                      headers={"Authorization": f"Bearer {owner}"}, timeout=20)
    made.raise_for_status()
    return made.json()["token"], made.json()["id"]


async def session_calls(token: str, *calls):
    server = StdioServerParameters(command=sys.executable, args=["-m", "agent.synapse_stdio"],
                                   env={**os.environ, "PYTHONPATH": str(REPO), "SYNAPSEIQ_BACKEND_URL": BACKEND,
                                        "SYNAPSEIQ_TOKEN": token})
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        names = sorted(tool.name for tool in (await session.list_tools()).tools)
        results = []
        for name, arguments in calls:
            result = await session.call_tool(name, arguments)
            results.append(result.structuredContent or json.loads(result.content[0].text))
        return names, results


@pytest.mark.asyncio
async def test_external_client_reads_governed_data_with_a_personal_token():
    token, token_id = mint("dev-south")
    query = {"workspace": "retail", "name": "query_orders",
             "arguments": {"group_by": ["region"], "metrics": [{"op": "count", "alias": "orders"}]}}
    names, (spaces, discovered, answered, access) = await session_calls(
        token, ("workspaces", {}), ("discover", {"workspace": "retail"}), ("call", query),
        ("my_access", {"workspace": "retail"}))
    assert names == ["call", "discover", "get_approval", "glossary", "list_approvals", "my_access", "workspaces"]
    assert access["row_scope"] == {"region": "South"}  # added with `synapse build --discover`
    assert all(set(w["roles"]) <= {"analyst", "reader", "sql"} for w in spaces["workspaces"]), spaces
    assert any(tool["name"] == "query_orders" for tool in discovered["tools"])
    assert {row["region"] for row in answered["rows"]} == {"South"}  # the owner's row scope travels with the token
    assert answered["policy"]["row_scope"] == {"region": "South"}
    httpx.delete(f"{BACKEND}/v1/tokens/{token_id}", headers={"Authorization": "Bearer dev-south"}, timeout=20).raise_for_status()
    _, (refused,) = await session_calls(token, ("workspaces", {}))
    assert "401" in json.dumps(refused) or "unauthorized" in json.dumps(refused), refused
