import asyncio

from agent.planner import DemoPlanner, similar_examples

EXAMPLES = [{"question": "Category leaderboard by distinct order volume",
             "sql": "SELECT category, COUNT(order_id) AS orders FROM curated.orders GROUP BY category"}]
SQL_TOOL = {"name": "run_readonly_sql", "inputSchema": {"type": "object", "properties": {"sql": {"type": "string"}}}}


def test_similar_examples_ignores_stop_words_and_ranks_by_overlap():
    ranked = similar_examples("Show me the category leaderboard by distinct order volume", EXAMPLES)
    assert ranked[0][0] == 1.0
    assert similar_examples("Net revenue for Electronics", EXAMPLES)[0][0] < 0.3


def test_demo_planner_reuses_verified_sql_only_when_sql_tool_is_allowed():
    planner = DemoPlanner()
    plan = asyncio.run(planner.plan("category leaderboard by distinct order volume", [SQL_TOOL],
                                    {"examples": EXAMPLES}, [], None))
    assert plan.tool == "run_readonly_sql" and plan.arguments["sql"] == EXAMPLES[0]["sql"]
    typed_only = asyncio.run(planner.plan("category leaderboard by distinct order volume", [],
                                          {"examples": EXAMPLES}, [], None))
    assert typed_only.tool != "run_readonly_sql"


def test_profiled_catalog_values_extend_planner_filters():
    from agent.planner import PROFILED_VALUES, category_filters, profiled_values
    tools = [{"name": "query_orders", "_meta": {"column_values": {"category": ["Electronics", "Garden"]}}}]
    token = PROFILED_VALUES.set(profiled_values(tools))
    try:
        assert {"column": "category", "op": "eq", "value": "Garden"} in category_filters("orders for garden in October")
    finally:
        PROFILED_VALUES.reset(token)
    assert all(item.get("value") != "Garden" for item in category_filters("orders for garden in October"))
