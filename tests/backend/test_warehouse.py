"""PostgreSQL warehouse adapter parity with the in-memory fixture adapter.

Needs a server: SYNAPSEIQ_TEST_WAREHOUSE=postgresql://synapseiq@127.0.0.1:55432/postgres (automation/postgres.sh).
"""
import json
import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from automation.real_data import load_postgres
from backend.adapters import FIXTURES
from backend.warehouse import Warehouse
from mcp_server.app import create_app
from tests.backend.test_backend import call, configured  # noqa: F401  (pytest fixture)

SERVER = os.environ.get("SYNAPSEIQ_TEST_WAREHOUSE")
pytestmark = pytest.mark.skipif(not SERVER, reason="set SYNAPSEIQ_TEST_WAREHOUSE to a PostgreSQL server URL")

CASES = [
    ("query_orders", {"group_by": ["region"], "metrics": [{"op": "sum", "column": "order_amount", "alias": "total"}]}),
    ("query_order_facts", {"group_by": ["segment"], "metrics": [{"op": "sum", "column": "net_amount", "alias": "net"}]}),
    ("query_return_facts", {"group_by": ["category"], "metrics": [{"op": "count", "alias": "n"}]}),
    ("query_orders", {"time_grain": {"column": "order_date", "grain": "month"}, "group_by": ["region"],
                      "metrics": [{"op": "sum", "column": "order_amount", "alias": "total"}]}),
    ("query_order_facts", {"time_grain": {"column": "order_date", "grain": "week"},
                           "metrics": [{"op": "count", "alias": "n"}]}),
    ("run_readonly_sql", {"sql": "SELECT region, COUNT(*) AS n FROM curated.orders GROUP BY region ORDER BY region"}),
    ("run_readonly_sql", {"sql": "SELECT o.region, SUM(r.refund_amount) AS refunds FROM curated.orders o "
                                 "JOIN curated.returns r ON r.order_id = o.order_id AND r.region = o.region "
                                 "GROUP BY o.region ORDER BY o.region"}),
]


@pytest.fixture
def warehouse():
    name = "synapseiq_wh_" + uuid4().hex[:12]
    with psycopg.connect(SERVER, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    url = SERVER.rsplit("/", 1)[0] + "/" + name
    load_postgres(json.loads((FIXTURES / "catalog.json").read_text()), url)
    yield url
    with psycopg.connect(SERVER, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


def rows(response):
    if response.status_code != 200:  # same refusal (code) on both adapters, e.g. row_scope for raw SQL
        return response.status_code, response.json()["error"]["code"]
    return sorted(json.dumps(row, sort_keys=True) for row in response.json()["rows"])


def started(app):
    client = TestClient(app)
    client.__enter__()
    for _ in range(60):
        if client.get("/ready").is_success:
            return client
    pytest.fail("backend did not start")


def test_warehouse_matches_fixture_and_keeps_policy(configured, warehouse):  # noqa: F811
    memory = started(configured[0])
    database = started(create_app(adapter=Warehouse(warehouse)))
    try:
        for name, arguments in CASES:
            for actor in ("analyst", "south"):
                assert rows(call(database, name, arguments, actor)) == rows(call(memory, name, arguments, actor)), (name, actor)
        assert call(database, "run_readonly_sql", {"sql": "SELECT email FROM curated.customers"}).status_code == 403
        south = call(database, "query_orders", {"group_by": ["region"], "metrics": [{"op": "count", "alias": "n"}]}, "south")
        assert {row["region"] for row in south.json()["rows"]} == {"South"}
        cubic = {"sql": "SELECT a.order_id FROM curated.orders AS a JOIN curated.orders AS b ON a.order_id < b.order_id "
                        "JOIN curated.orders AS c ON b.order_id < c.order_id"}
        refused = call(database, "run_readonly_sql", cubic)
        assert (refused.status_code, refused.json()["error"]["code"]) == (422, "scan_too_large"), refused.text
        estimate = call(database, "query_order_facts", {"limit": 5}).json()
        assert estimate["rows"] and "rows_scanned" in json.dumps(estimate)
    finally:
        memory.__exit__(None, None, None)
        database.__exit__(None, None, None)
