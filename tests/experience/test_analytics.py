from types import SimpleNamespace

import httpx
import pytest
from azure.core.credentials import AccessToken

from agent.planner import AzurePlanner, DemoPlanner, choose_tools
from agent.verifier import result_contract, verify_contract


def tool(source, columns, *, grain=None, review=None, distinct=(), ranking=True):
    name = "query_" + source.split(".")[-1]
    return {
        "name": name,
        "inputSchema": {"type": "object", "properties": {
            "columns": {"type": "array", "items": {"enum": columns}},
            **({"order_by": {"type": "array"}, "limit": {"minimum": 1, "maximum": 1000}} if ranking else {}),
            "metrics": {"items": {"oneOf": [
                {"type": "object", "properties": {"op": {"enum": ["count", "sum", "avg", "min", "max"]}}},
                *({"type": "object", "properties": {"op": {"const": "count_distinct"}, "column": {"const": column}}}
                  for column in distinct),
            ]}},
        }},
        "_meta": {"source": source, "dataset_id": source, "row_grain": grain, "reviewed_view": review},
    }


def catalog():
    orders = ["order_id", "order_amount", "order_date", "customer_id", "region", "category"]
    returns = ["return_id", "order_id", "refund_amount", "return_date", "region", "reason"]
    return [
        tool("curated.orders", orders),
        tool("curated.customers", ["customer_id", "segment", "region"]),
        tool("curated.returns", returns),
        tool("curated.order_facts", [column for column in orders if column != "customer_id"]
             + ["segment", "country", "net_amount", "refund_amount", "returned_flag"], grain="order"),
        tool("curated.return_facts", returns + ["category", "segment", "country"], grain="return_event"),
        {"name": "run_readonly_sql", "inputSchema": {"type": "object"}},
    ]


async def plan(question, *, tools=None, glossary=None, mode="auto"):
    tools = catalog() if tools is None else tools
    return await DemoPlanner().plan(question, choose_tools(tools, mode),
                                    {"_discovered_tools": tools, **(glossary or {})}, [], None)


@pytest.mark.asyncio
async def test_projection_grain_groups_and_periods():
    result = await plan("Show order IDs and return dates for damaged returns during May 2025")
    assert result.tool == "query_return_facts"
    assert result.arguments == {
        "columns": ["order_id", "return_date"],
        "filters": [{"column": "reason", "op": "eq", "value": "Damage"},
                    {"column": "return_date", "op": "gte", "value": "2025-05-01"},
                    {"column": "return_date", "op": "lt", "value": "2025-06-01"}],
    }
    result = await plan("Count returned orders by customer segment and country in December 2025")
    assert result.tool == "query_order_facts"
    assert result.arguments["group_by"] == ["segment", "country"]
    assert {"column": "returned_flag", "op": "eq", "value": 1} in result.arguments["filters"]
    result = await plan("Compare order amounts in December 2025 and January 2026")
    assert [label for label, _ in result.variants] == ["December 2025", "January 2026"]


@pytest.mark.asyncio
async def test_composite_projection_and_compatible_measures():
    listing = await plan("List order IDs and region in Q4 2025")
    assert listing.arguments["columns"] == ["order_id", "region"]
    assert listing.arguments["filters"][1]["value"] == "2026-01-01"
    measures = await plan("Count orders and total order amount for each customer segment")
    assert measures.tool == "query_order_facts"
    assert [item["op"] for item in measures.arguments["metrics"]] == ["count", "sum"]
    assert measures.arguments["group_by"] == ["segment"]
    incompatible = await plan("Count orders and average refund amount for each category")
    assert incompatible.tool is None


@pytest.mark.asyncio
async def test_reviewed_exact_grain_and_glossary():
    tools = catalog() + [
        tool("copilot_views.same_shape_unreviewed", ["region", "net_revenue"]),
        tool("copilot_views.extra_dimension", ["region", "country", "net_revenue"], review={
            "source": "curated.order_facts", "group_by": ["region", "country"], "metrics": ["net_revenue"]}),
        tool("copilot_views.actual_candidate", ["region", "net_revenue"], review={
            "source": "curated.order_facts", "group_by": ["region"], "metrics": ["net_revenue"]}),
    ]
    candidate = await plan("Show net revenue for each region", tools=tools)
    assert candidate.tool == "query_actual_candidate"
    assert candidate.arguments == {"columns": ["region", "net_revenue"]}
    filtered = await plan("Net revenue per region for Home in November 2026", tools=tools)
    assert filtered.tool == "query_order_facts"
    entry = {"term": "recognized sales", "object_name": "curated.order_facts", "sql_expression": "AVG(net_amount)"}
    approved = await plan("Recognized sales by country", glossary={"entries": [entry]})
    assert approved.arguments["metrics"] == [{"op": "avg", "column": "net_amount", "alias": "recognized_sales"}]
    conflict = await plan("Recognized sales by country", glossary={"entries": [entry, {**entry, "sql_expression": "SUM(net_amount)"}]})
    assert conflict.tool is None and conflict.clarify
    assert (await plan("Revenue by category")).tool is None


@pytest.mark.asyncio
async def test_scoped_alternatives_require_discovery_and_safe_grain():
    typed = await plan("Average refund amount across regions", mode="typed")
    assert typed.tool == "query_returns"
    filtered = await plan("Average refund amount across customer segments", mode="typed")
    assert filtered.tool == "query_return_facts"
    missing = [item for item in catalog() if item["name"] not in {"query_return_facts", "run_readonly_sql"}]
    result = await plan("Average refund amount across customer segments", tools=missing)
    assert result.tool is None and "grain" in result.clarify
    fallback = await plan("Average refund amount across customer segments", mode="sql")
    assert fallback.tool == "run_readonly_sql"
    assert "JOIN curated.orders" in fallback.arguments["sql"] and "JOIN curated.customers" in fallback.arguments["sql"]


@pytest.mark.asyncio
async def test_live_planner_uses_the_same_scoped_catalog_via_real_sdk(monkeypatch):
    import json

    tools = catalog()
    body = {}

    async def transport(request):
        body.update(json.loads(request.content))
        return httpx.Response(200, json={"id": "local-mock", "choices": [{"message": {
            "content": json.dumps({"tool": "query_order_facts", "arguments": {
                "group_by": ["segment"], "metrics": [{"op": "avg", "column": "order_amount", "alias": "avg_order_amount"}],
            }})
        }}]})

    async def get_token(*args, **kwargs):
        return AccessToken("synthetic-token", 4_000_000_000)

    async def close():
        pass

    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://synthetic-openai.invalid")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "synthetic-deployment")
    credential = SimpleNamespace(get_token=get_token, close=close)
    live = AzurePlanner(http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)), credential=credential)
    try:
        question = "Average order amount for each customer segment"
        result = await live.plan(question, tools, {"_discovered_tools": tools, "entries": []}, [], None)
        assert result == await plan(question, tools=tools)
        prompt = json.loads(body["messages"][1]["content"])
        assert prompt["workspace_glossary"] == {"entries": []}
        assert {item["metadata"]["row_grain"] for item in prompt["discovered_sources"]} >= {"order", "return_event"}
        assert all("rows" not in item for item in prompt["discovered_sources"])
    finally:
        await live.close()


@pytest.mark.asyncio
async def test_openai_compatible_planner_runs_without_azure(monkeypatch):
    import json

    from agent.planner import OpenAICompatiblePlanner, make_planner

    tools = catalog()
    seen = {}

    async def transport(request):
        seen.update(url=str(request.url), auth=request.headers.get("authorization"), body=json.loads(request.content))
        return httpx.Response(200, json={"id": "local", "choices": [{"message": {"content": json.dumps({
            "tool": "query_order_facts", "arguments": {
                "group_by": ["segment"], "metrics": [{"op": "avg", "column": "order_amount", "alias": "avg_order_amount"}],
            }})}}]})

    monkeypatch.setenv("SYNAPSEIQ_LLM_MODEL", "llama3.1")
    monkeypatch.setenv("SYNAPSEIQ_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.delenv("SYNAPSEIQ_LLM_API_KEY", raising=False)
    live = OpenAICompatiblePlanner(http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)))
    try:
        question = "Average order amount for each customer segment"
        assert await live.plan(question, tools, {"_discovered_tools": tools}, [], None) == await plan(question, tools=tools)
        assert seen["url"] == "http://127.0.0.1:11434/v1/chat/completions" and seen["body"]["model"] == "llama3.1"
        assert seen["body"]["response_format"] == {"type": "json_object"} and seen["auth"] == "Bearer local"
    finally:
        await live.close()
    monkeypatch.setenv("SYNAPSEIQ_PLANNER", "demo")
    assert isinstance(make_planner(False), DemoPlanner)
    monkeypatch.setenv("SYNAPSEIQ_PLANNER", "gpt")
    with pytest.raises(RuntimeError):
        make_planner(True)


def test_verifier_expects_the_time_bucket_column():
    contract = result_contract("query_orders", {"time_grain": {"column": "order_date", "grain": "month"},
                                                "group_by": ["region"],
                                                "metrics": [{"op": "count", "alias": "n"}]}, {"source": "curated.orders"})
    assert contract["groups"] == ["order_date_month", "region"]
    assert contract["fields"] == ["order_date_month", "region", "n"] and not contract["one_row"]


def test_verifier_rejects_wrong_identity_shape_grain_and_source():
    contract = result_contract("query_orders", {"group_by": ["region"], "metrics": [
        {"op": "count", "alias": "order_count"}]}, {"source": "curated.orders"})
    base = {"workspace_id": "retail", "actor": "user", "correlation_id": "run",
            "sources": [{"object_name": "curated.orders"}], "row_count": 1,
            "rows": [{"region": "South", "order_count": 2}]}

    def verify(**changes):
        return verify_contract({**base, **changes}, contract, "retail", "user", "run")

    assert verify() == ""
    assert verify(sources=[{"object_name": "curated.returns"}]) == "source_mismatch"
    assert verify(rows=[{"region": "South", "order_count": 2, "extra": 1}]) == "projection_mismatch"
    assert verify(row_count=4) == "row_count_mismatch"
    assert verify(actor="another") == "response_identity_mismatch"
    assert verify(rows=base["rows"] * 2, row_count=2) == "duplicate_group"


@pytest.mark.asyncio
async def test_ranked_groups_and_ranked_projected_rows():
    grouped = await plan("Top 3 customer segments by average order amount in February 2025")
    assert grouped.tool == "query_order_facts"
    assert grouped.arguments["group_by"] == ["segment"] and grouped.arguments["limit"] == 3
    assert grouped.arguments["order_by"] == [
        {"column": "avg_order_amount", "direction": "desc"}, {"column": "segment", "direction": "asc"},
    ]
    rows = await plan("Bottom 2 order IDs and order amounts by order amount")
    assert rows.tool == "query_orders"
    assert rows.arguments["columns"] == ["order_id", "order_amount"]
    assert rows.arguments["order_by"][0] == {"column": "order_amount", "direction": "asc"}
    hidden = await plan("Top 2 order IDs by order amount")
    assert hidden.tool == "run_readonly_sql"
    assert "TOP (2) s0.order_id FROM" in hidden.arguments["sql"]
    assert "ORDER BY s0.order_amount DESC" in hidden.arguments["sql"]
    entity = await plan("Top 10 orders by order amount")
    assert entity.tool == "query_orders" and entity.arguments["columns"] == ["order_id", "order_amount"]
    monthly = await plan("Monthly net sales by region")
    assert monthly.arguments["time_grain"] == {"column": "order_date", "grain": "month"}
    assert monthly.arguments["group_by"] == ["region"]
    assert (await plan("Orders by week")).arguments["metrics"][0]["op"] == "count"
    assert (await plan("Top 3 customer segments")).tool is None
    assert (await plan("Top 2 order IDs by order amount", mode="typed")).tool is None
    minimal = [item for item in catalog() if item["name"] not in {"query_orders", "query_order_facts"}]
    minimal.append(tool("curated.orders", ["order_id", "order_amount"], ranking=False))
    assert (await plan("Top 2 order IDs and order amounts by order amount", mode="typed", tools=minimal)).tool is None


@pytest.mark.asyncio
async def test_event_grain_distinct_capability_and_date_basis():
    distinct = [item for item in catalog() if item["name"] != "query_return_facts"]
    distinct.append(tool("curated.return_facts", ["order_id", "return_id", "return_date", "segment", "reason"],
                         grain="return_event", distinct=("order_id",)))
    precise = "Count unique orders with returns recorded by customer segment in April 2025"
    events = await plan("Count return events by customer segment in April 2025", tools=distinct)
    assert events.tool == "query_return_facts" and events.arguments["metrics"][0]["column"] == "return_id"
    entities = await plan(precise, tools=distinct)
    assert entities.tool == "query_return_facts"
    assert entities.arguments["metrics"] == [{"op": "count_distinct", "column": "order_id", "alias": "returned_order_count"}]
    assert {item["column"] for item in entities.arguments["filters"]} == {"return_date"}
    unsupported = await plan(precise, mode="typed")
    assert unsupported.tool is None
    fallback = await plan(precise, mode="sql")
    assert "COUNT(DISTINCT" in fallback.arguments["sql"]
    cohort = await plan("Count returned orders placed by country in April 2025")
    assert cohort.tool == "query_order_facts"
    assert {item["column"] for item in cohort.arguments["filters"]} == {"order_date", "returned_flag"}
    between = await plan("List order IDs and return dates for returns from orders placed in April 2025")
    assert between.tool == "run_readonly_sql"
    assert "JOIN curated.orders" in between.arguments["sql"] and ".order_date >= " in between.arguments["sql"]


@pytest.mark.asyncio
async def test_ordered_reviewed_view_and_absent_candidate():
    answer = "Bottom 2 regions by net revenue"
    reviewed = tool("copilot_views.region_result", ["region", "net_revenue"], review={
        "source": "curated.order_facts", "group_by": ["region"], "metrics": ["net_revenue"],
    })
    ordered = await plan(answer, tools=[*catalog(), reviewed])
    assert ordered.tool == "query_region_result"
    assert ordered.arguments["order_by"][0] == {"column": "net_revenue", "direction": "asc"}
    restored = await plan(answer)
    assert restored.tool == "query_order_facts"


@pytest.mark.asyncio
async def test_numeric_predicates_and_exclusions_preserve_scope():
    ranked = await plan("Top 4 order IDs and order amounts by order amount where order amount is above 125")
    assert ranked.tool == "query_orders"
    assert ranked.arguments["filters"] == [{"column": "order_amount", "op": "gt", "value": 125.0}]
    boundary = await plan("Top 4 order IDs by order amount where order amount is above 125")
    assert "WHERE s0.order_amount > 125.0 ORDER BY" in boundary.arguments["sql"]
    assert (await plan("List order IDs excluding South")).tool is None
    assert (await plan("Show order IDs where order amount is between 10 and 30")).tool is None
    buyers = await plan("Which customers submitted returns during September 2026?")
    assert buyers.tool == "run_readonly_sql"
    assert "SELECT DISTINCT" in buyers.arguments["sql"]
    assert "JOIN curated.orders" in buyers.arguments["sql"]
    assert "return_date >= '2026-09-01'" in buyers.arguments["sql"]


@pytest.mark.asyncio
async def test_grouping_possessives_infer_refund_and_business_grain():
    refunds = await plan("How much was refunded for every customer segment during March 2025?")
    assert refunds.tool == "query_return_facts"
    assert refunds.arguments["group_by"] == ["segment"]
    assert refunds.arguments["metrics"][0]["column"] == "refund_amount"
    events = await plan("Count return-events for each country's March 2025 total")
    assert events.tool == "query_return_facts" and events.arguments["group_by"] == ["country"]
    business = await plan("Each region's net revenue after refunds in February 2025")
    assert business.tool == "query_order_facts"
    assert business.arguments["metrics"][0]["column"] == "net_amount"
    assert business.arguments["group_by"] == ["region"]


@pytest.mark.asyncio
async def test_relationship_projection_and_natural_sort():
    listing = await plan("Show order IDs with customer segment and order amount sorted by order amount descending")
    assert listing.tool == "query_order_facts"
    assert listing.arguments["columns"] == ["order_id", "segment", "order_amount"]
    assert listing.arguments["order_by"][0] == {"column": "order_amount", "direction": "desc"}
    assert "limit" not in listing.arguments
    returned = await plan("List each returned order's ID and refund amount for orders placed in March 2025")
    assert returned.tool == "query_order_facts"
    assert returned.arguments["columns"] == ["order_id", "refund_amount"]
    assert {"column": "returned_flag", "op": "eq", "value": 1} in returned.arguments["filters"]
    amounts = await plan("Count orders from the electronic product category in November 2025")
    assert amounts.arguments["filters"][0] == {"column": "category", "op": "eq", "value": "Electronics"}
    highest = await plan("Which customer segment recorded the highest average refund amount?")
    assert highest.tool == "query_return_facts" and highest.arguments["limit"] == 1
    assert highest.arguments["metrics"][0]["op"] == "avg"


@pytest.mark.asyncio
async def test_group_determiners_and_english_projection_bounds():
    returned = await plan("Count orders that were returned, grouped by their originating order's product category")
    assert returned.tool == "query_order_facts"
    assert returned.arguments["group_by"] == ["category"]
    assert returned.arguments["filters"] == [{"column": "returned_flag", "op": "eq", "value": 1}]
    refunds = await plan("How much was refunded by its associated order's region?")
    assert refunds.arguments["group_by"] == ["region"]
    assert refunds.arguments["metrics"][0]["column"] == "refund_amount"
    ordered = await plan("Show the first twenty-three order IDs with customer segment, ordered by order ID")
    assert ordered.tool == "query_order_facts" and ordered.arguments["limit"] == 23
    assert ordered.arguments["columns"] == ["order_id", "segment"]
    assert ordered.arguments["order_by"] == [{"column": "order_id", "direction": "asc"}]
