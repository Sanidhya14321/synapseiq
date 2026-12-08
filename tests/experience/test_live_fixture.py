"""Exercise the experience HTTP boundary against a separately running fixture stack."""
import asyncio
import os
from uuid import uuid4

import httpx
import pytest

from agent.gateway import Gateway

pytestmark = pytest.mark.skipif(os.getenv("SYNAPSEIQ_RUN_EXPERIENCE_HTTP") != "1",
                                reason="requires a running synthetic fixture stack")


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_mcp_catalog_push_and_governed_chat_roundtrip():
    backend = os.getenv("SYNAPSEIQ_TEST_BACKEND_URL", "http://127.0.0.1:8000")
    chat = os.getenv("SYNAPSEIQ_CHAT_URL", "http://127.0.0.1:8002")
    async with httpx.AsyncClient(trust_env=False, timeout=20) as http:
        gateway = Gateway(http, backend, None)
        actor = await gateway.actor("dev-analyst", "retail")
        before = {item["name"] for item in await gateway.discover(actor, str(uuid4()))}
        if "query_returns_nov" in before:
            pytest.skip("start a fresh fixture database to verify new tool arrival")
        changed, ready = asyncio.Event(), asyncio.Event()

        async def listener():
            from mcp import types

            async def notice(message):
                if isinstance(message, types.ServerNotification) and isinstance(message.root, types.ToolListChangedNotification):
                    changed.set()

            async with gateway.mcp(actor, "catalog-experience-test", None, notice) as session:
                await session.list_tools()
                ready.set()
                await asyncio.Future()

        listener_task = asyncio.create_task(listener())
        try:
            await asyncio.wait_for(ready.wait(), 5)
            run = str(uuid4())
            payload = {"workspace_id": "retail", "event_id": run, "correlation_id": run,
                       "source_run_id": run, "event_type": "dataset.published", "asset": {
                           "id": "curated.returns_nov", "kind": "dataset", "schema": "curated", "name": "returns_nov",
                       }}
            response = await http.post(f"{backend}/admin/refresh", json=payload,
                                       headers={**bearer("dev-notifier"), "X-Correlation-ID": run})
            response.raise_for_status()
            await asyncio.wait_for(changed.wait(), 10)
            after = {item["name"] for item in await gateway.discover(actor, str(uuid4()))}
            assert "query_returns_nov" in after
        finally:
            listener_task.cancel()
            await asyncio.gather(listener_task, return_exceptions=True)

        base = f"{chat}/v1/chat/retail"
        thread = str(uuid4())

        async def ask(question, token="dev-analyst"):
            response = await http.post(f"{base}/ask", headers=bearer(token), json={
                "thread_id": thread, "request_id": str(uuid4()), "question": question,
            })
            response.raise_for_status()
            return response.json()

        discovered = await ask("Describe curated.returns_nov")
        assert discovered["status"] == "success" and discovered["result"]["dataset_id"] == "curated.returns_nov"
        assert discovered["result"]["sources"][0]["source_run_id"] == run

        south = await ask("Count orders", "dev-south")
        all_rows = await ask("Count orders")
        assert south["result"]["rows"][0]["order_count"] < all_rows["result"]["rows"][0]["order_count"]

        blocked = await ask("Show all customer emails")
        assert blocked["status"] in {"denied", "error"} and blocked["result"] is None
        scored = await ask("What is the return probability for a South Electronics order amount of 240?")
        probabilities = scored["result"]["rows"]
        assert scored["status"] == "success" and 0 <= probabilities[0]["return_probability"] <= 1

        requested = await ask("Check drift for curated.order_facts", "dev-operator")
        assert requested["status"] == "approval_required"
        approval_id = requested["approval"]["approval_id"]
        approval_path = f"{backend}/v1/workspaces/retail/approvals/{approval_id}"
        review = await http.post(approval_path, json={"decision": "approved"}, headers={
            **bearer("dev-reviewer"), "X-Correlation-ID": requested["correlation_id"],
        })
        review.raise_for_status()
        assert review.json()["correlation_id"] == requested["correlation_id"]
        decision_url = f"{base}/approvals/{approval_id}"
        replay = {"thread_id": thread, "decision": "resume"}
        first = await http.post(decision_url, json=replay, headers=bearer("dev-operator"))
        first.raise_for_status()
        second = await http.post(decision_url, json=replay, headers=bearer("dev-operator"))
        assert first.json() == second.json()
        job_id = first.json()["result"]["job_id"]
        completed = await ask(f"Job status {job_id}", "dev-operator")
        assert completed["result"]["drift_detected"] and completed["result"]["psi"]["category"] == 0.31

        # Exercise the real chat persistence boundary and stable feedback ID.
        for _ in range(2):
            saved = await http.post(f"{base}/feedback", headers=bearer("dev-analyst"), json={
                "thread_id": thread, "question_id": all_rows["question_id"], "rating": -1,
                "correction": "Show the order denominator.",
            })
            saved.raise_for_status()
        assert saved.json()["data"]["question_id"] == all_rows["question_id"]

        joined = await ask("Average order amount per customer segment")
        assert joined["status"] == "success" and joined["tool"] == "query_order_facts"
        for _ in range(3):
            control = await http.post(f"{backend}/v1/workspaces/retail/tools/run_readonly_sql",
                                      headers=bearer("dev-analyst"), json={"arguments": {"sql": (
                "SELECT c.segment, AVG(o.order_amount) AS avg_order_amount FROM curated.orders AS o "
                "JOIN curated.customers AS c ON o.customer_id = c.customer_id AND o.region = c.region GROUP BY c.segment"
            )}})
            if control.status_code != 429:
                break
            # The analyst's per-minute budget may be spent by suites that ran just before; honor Retry-After.
            await asyncio.sleep(int(control.headers.get("Retry-After", "60")) + 1)
        control.raise_for_status()
        expected = {row["segment"]: row["avg_order_amount"] for row in control.json()["rows"]}
        actual = {row["segment"]: row["avg_order_amount"] for row in joined["result"]["rows"]}
        assert actual == pytest.approx(expected)
        assert joined["result"]["sources"][0]["object_name"] == "curated.order_facts"

        fallback = await ask("Join orders to customers and show average order amount per customer segment")
        assert fallback["status"] == "success" and fallback["tool"] == "run_readonly_sql"
        assert {source["object_name"] for source in fallback["result"]["sources"]} == {
            "curated.orders", "curated.customers",
        }
        assert {row["segment"]: row["avg_order_amount"] for row in fallback["result"]["rows"]} == pytest.approx(expected)

        refunds = await ask("Average refund amount for each customer segment during November 2026")
        assert refunds["status"] == "success" and refunds["tool"] == "query_return_facts"

        listing = await ask("List order IDs and return dates for damaged returns in October 2026")
        assert listing["status"] == "success" and listing["tool"] == "query_return_facts"
        direct_listing = await http.post(f"{backend}/v1/workspaces/retail/tools/query_returns",
                                         headers=bearer("dev-analyst"), json={"arguments": {
            "columns": ["order_id", "return_date"], "filters": [
                {"column": "reason", "op": "eq", "value": "Damage"},
                {"column": "return_date", "op": "gte", "value": "2026-10-01"},
                {"column": "return_date", "op": "lt", "value": "2026-11-01"},
            ],
        }})
        direct_listing.raise_for_status()
        assert sorted((row["order_id"], row["return_date"]) for row in listing["result"]["rows"]) == sorted(
            (row["order_id"], row["return_date"]) for row in direct_listing.json()["rows"]
        )

        comparison = await ask("Return rate by product category in October vs November 2026")
        assert comparison["status"] == "success"
        assert len(comparison["result"]["sql_statements"]) == 2
        assert {row["period"] for row in comparison["result"]["rows"]} == {"October 2026", "November 2026"}

        raw_orders = await http.post(f"{backend}/v1/workspaces/retail/tools/query_orders",
                                     headers=bearer("dev-analyst"),
                                     json={"arguments": {"columns": ["order_id", "order_amount"]}})
        raw_orders.raise_for_status()
        ranked = await ask("Bottom 3 order IDs and order amounts by order amount")
        control = sorted(raw_orders.json()["rows"], key=lambda row: (row["order_amount"], row["order_id"]))
        assert ranked["tool"] == "query_orders" and ranked["result"]["rows"] == control[:3]
        hidden = await ask("Top 2 order IDs by order amount")
        top = sorted(raw_orders.json()["rows"], key=lambda row: (-row["order_amount"], row["order_id"]))
        assert hidden["tool"] == "run_readonly_sql"
        assert hidden["result"]["rows"] == [{"order_id": row["order_id"]} for row in top[:2]]

        returned = await http.post(f"{backend}/v1/workspaces/retail/tools/query_return_facts",
                                   headers=bearer("dev-analyst"), json={"arguments": {
            "columns": ["order_id", "segment"], "filters": [
                {"column": "return_date", "op": "gte", "value": "2026-10-01"},
                {"column": "return_date", "op": "lt", "value": "2026-11-01"},
            ],
        }})
        returned.raise_for_status()
        expected_counts = {}
        for row in returned.json()["rows"]:
            expected_counts.setdefault(row["segment"], set()).add(row["order_id"])
        distinct = await ask("Count unique orders with returns recorded by customer segment in October 2026")
        assert distinct["status"] == "success" and distinct["tool"] == "query_return_facts"
        assert {row["segment"]: row["returned_order_count"] for row in distinct["result"]["rows"]} == {
            segment: len(orders) for segment, orders in expected_counts.items()
        }

        for prompt, name in (
            ("Draft a daily retail refresh pipeline at 08:30 IST", "author_pipeline"),
            ("Write back order 1001 in South as reviewed", "write_back"),
        ):
            proposed = await ask(prompt, "dev-reviewer")
            assert proposed["status"] == "approval_required" and proposed["tool"] == name
            approval = proposed["approval"]["approval_id"]
            declined = await http.post(f"{base}/approvals/{approval}", headers=bearer("dev-reviewer"),
                                       json={"thread_id": thread, "decision": "declined"})
            declined.raise_for_status()
            assert declined.json()["status"] == "declined"


@pytest.mark.asyncio
async def test_synapse_generated_connector_enforces_backend_governance():
    """The agent's default tool path is the MCP server generated by 2nd Brain Labs Synapse."""
    from agent.gateway import ServiceError
    from agent.synapse_connector import SERVER_NAME

    backend = os.getenv("SYNAPSEIQ_TEST_BACKEND_URL", "http://127.0.0.1:8000")
    async with httpx.AsyncClient(trust_env=False, timeout=20) as http:
        synapse = Gateway(http, backend, None, transport="synapse")
        native = Gateway(http, backend, None, transport="mcp")
        assert SERVER_NAME == "synapseiq_governed" and synapse.synapse is not None
        analyst = await synapse.actor("dev-analyst", "retail")
        south = await synapse.actor("dev-south", "retail")
        # Same governed catalog as the native MCP endpoint, including planner metadata.
        via_synapse = await synapse.discover(analyst, str(uuid4()))
        via_native = await native.discover(analyst, str(uuid4()))
        assert {t["name"] for t in via_synapse} == {t["name"] for t in via_native}
        assert any(t.get("meta", {}).get("dataset_id") for t in via_synapse)
        # Row scope is enforced by the backend for each caller identity.
        rows = {}
        for actor in (analyst, south):
            result = await synapse.execute(actor, "query_order_facts", {"columns": ["region"], "limit": 100},
                                           str(uuid4()), str(uuid4()))
            rows[actor.id] = {row["region"] if isinstance(row, dict) else row[0] for row in result["rows"]}
        assert rows[south.id] == {"South"} and len(rows[analyst.id]) > 1
        # `my_access` arrived with a live `synapse build --discover` (docs/demo/discover-live-update.md).
        policy = await synapse.access(south, str(uuid4()))
        assert policy["row_scope"] == {"region": "South"} and "region = South" in policy["summary"]
        # Policy refusals keep their governed status and code.
        with pytest.raises(ServiceError) as denied:
            await synapse.execute(analyst, "retrain_return_model", {}, str(uuid4()), str(uuid4()))
        assert denied.value.status == 403
        # A request without valid credentials is refused, never answered anonymously.
        with pytest.raises(ServiceError):
            await synapse.discover(type(analyst)("nobody", "invalid-token", "retail", analyst.route_id), str(uuid4()))
