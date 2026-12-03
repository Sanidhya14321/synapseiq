"""Check the executed bootstrap against the lake and publisher contracts."""
from contextlib import contextmanager
import io
import re
from types import SimpleNamespace

import pyarrow.parquet as parquet

from infra import deploy
from synapseiq_azure.clients import Azure


class Recorder:
    def __init__(self):
        self.batches = []

    def execute(self, statement, _params=()):
        self.batches.append(statement.strip())
        return self

    def fetchone(self):
        return (1,)

    def cursor(self):
        return self

    def close(self):
        pass


def test_sql_bootstrap_matches_seed_and_function_publishers(monkeypatch):
    config = {
        "lakeAccount": "syntheticlake", "sqlDatabase": "synapseiq", "dedicatedPool": "retaildw",
        "workspaceName": "demo", "sqlHost": "demo-ondemand.sql.azuresynapse.net",
        "identities": [{"purpose": purpose, "name": f"demo-{purpose}"} for purpose in ("catalog", "publisher")],
    }
    connections = {}
    blobs = {}
    monkeypatch.setattr(deploy, "sql", lambda _host, db, _credential: connections.setdefault(db, Recorder()))
    monkeypatch.setattr(deploy.secrets, "token_urlsafe", lambda _size: "synthetic")
    monkeypatch.setattr(deploy, "BlobServiceClient", lambda *_args: SimpleNamespace(
        get_blob_client=lambda container, path: SimpleNamespace(
            upload_blob=lambda content, *, overwrite: blobs.setdefault((container, path), content)
        )
    ))
    deploy.seed(config, credential=None)
    deploy.sql_setup(SimpleNamespace(south="south@example.invalid", north="north@example.invalid"),
                     config, credential=None)
    serverless = "\n".join(connections["synapseiq"].batches)
    dedicated = "\n".join(connections["retaildw"].batches)
    assert all("$(" not in batch for recorder in connections.values() for batch in recorder.batches)
    assert "CREATE DATABASE SCOPED CREDENTIAL WorkspaceIdentity" in serverless
    assert "GRANT REFERENCES ON DATABASE SCOPED CREDENTIAL::WorkspaceIdentity TO retail_reader" in serverless
    assert "DENY ADMINISTER DATABASE BULK OPERATIONS TO retail_reader" in serverless

    sources = dict(re.findall(
        r"CREATE EXTERNAL DATA SOURCE (\w+)\s+WITH \(LOCATION = 'https://syntheticlake\.dfs\.core\.windows\.net/(\w+)'",
        serverless,
    ))
    assert sources == {"RetailLake": "retail", "WorkLake": "work", "PublishedLake": "published"}
    external = re.findall(
        r"CREATE EXTERNAL TABLE (raw_retail\.\w+) \((.*?)\) WITH \(LOCATION = '([^']+)', DATA_SOURCE = (\w+)",
        serverless, re.S,
    )
    assert {name for name, *_ in external} == {
        "raw_retail.orders", "raw_retail.returns", "raw_retail.customers", "raw_retail.regions",
    }
    for _, ddl, path, source in external:
        table = parquet.read_table(io.BytesIO(blobs[(sources[source], path)]))
        declared = [column.strip().split()[0] for column in ddl.split(",")]
        assert table.column_names == declared
    for path in re.findall(r"FROM 'https://syntheticlake\.dfs\.core\.windows\.net/retail/([^']+\.csv)'", dedicated):
        assert ("retail", path) in blobs
    assert "MASKED WITH" in dedicated and "CREATE SECURITY POLICY" in dedicated

    roles = set(re.findall(r"CREATE ROLE (\w+)", serverless))
    assert set(re.findall(r"IS_ROLEMEMBER\('([^']+)'", serverless)) <= roles
    assert {"retail_north", "retail_south"} <= roles
    assert "CAST('masked' AS VARCHAR(120)) AS email" in serverless
    assert "CAST('masked' AS VARCHAR(30)) AS phone" in serverless

    publisher = Azure.__new__(Azure)
    runtime = Recorder()

    @contextmanager
    def runtime_sql():
        yield runtime

    publisher.sql = runtime_sql
    publisher.publish_landing("vendor_feed", "vendor/vendor_feed/synthetic.parquet")
    publisher.publish_scores("3f45c302-b1ba-4f7c-aa5e-673b905cf07c", "synthetic-run")
    publisher.increment("returns_nov", keep=True)
    assert publisher.order_matches(1, "South")
    publisher.storage = lambda container: SimpleNamespace(
        get_blob_client=lambda path: SimpleNamespace(
            upload_blob=lambda content, *, overwrite: blobs.setdefault((container, path), content)
        )
    )
    review_id = "3f45c302-b1ba-4f7c-aa5e-673b905cf07c"
    publisher.publish_review(review_id, 1, "South", "hold")

    generated = "\n".join(runtime.batches)
    assert set(re.findall(r"DATA_SOURCE='(\w+)'", generated)) == {"RetailLake", "WorkLake"}
    assert "CREATE OR ALTER VIEW access_policy.scope" in serverless
    assert "WHERE region IN (SELECT region FROM access_policy.scope)" in generated
    returns_view = next(batch for batch in connections["synapseiq"].batches
                        if batch.startswith("CREATE OR ALTER VIEW curated.returns AS"))
    assert "r.region" in returns_view.split("FROM")[0] and "r.region" in generated
    assert "SELECT 1 FROM raw_retail.orders WHERE order_id=%s AND region=%s" in generated
    assert "FROM OPENROWSET(BULK 'order_reviews/*.csv', DATA_SOURCE='PublishedLake'" in serverless
    assert blobs[("published", f"order_reviews/{review_id}.csv")] == f"{review_id},1,South,hold\n"
    assert "CREATE OR ALTER VIEW curated.model_training" in serverless
    assert "CREATE OR ALTER VIEW curated.returns_nov" not in serverless


def test_retail_relationships_preserve_grain_in_both_pool_releases(monkeypatch):
    import sqlite3

    class ViewRelease(Recorder):
        def __init__(self, existing=False):
            super().__init__()
            self.existing = existing

        def fetchone(self):
            return (1 if self.existing else None,)

    sources = """
        CREATE TABLE orders (order_id, customer_id, category, region, order_date, order_amount);
        CREATE TABLE customers (customer_id, region, segment);
        CREATE TABLE regions (region_name, country);
        CREATE TABLE returns (return_id, order_id, region, return_date, reason, refund_amount);
        INSERT INTO orders VALUES
          (10, 1, 'Home', 'South', '2026-10-01', 100),
          (20, 1, 'Sports', 'South', '2026-10-02', 80),
          (30, 3, 'Home', 'North', '2026-10-01', 200);
        INSERT INTO customers VALUES (1, 'South', 'Consumer'), (2, 'South', 'Business'), (3, 'North', 'Consumer');
        INSERT INTO regions VALUES ('South', 'India'), ('North', 'India');
        INSERT INTO returns VALUES
          (101, 10, 'South', '2026-11-01', 'Damaged', 10),
          (102, 10, 'South', '2026-11-02', 'Damaged', 15),
          (103, 30, 'North', '2026-11-02', 'Damaged', 20),
          (104, 10, 'North', '2026-11-02', 'Wrong region test', 90);
    """
    for dedicated in (False, True):
        release = ViewRelease()
        monkeypatch.setattr(deploy, "sql", lambda *_args: release)
        deploy.execute_sql("synthetic", "synthetic", None, "retail-facts.sql", {}, dedicated_views=dedicated)
        views = [batch for batch in release.batches if "VIEW curated." in batch]
        assert len(views) == 3
        if dedicated:
            assert all(batch.startswith("CREATE VIEW ") for batch in views)
            release.existing = True
            release.batches.clear()
            deploy.execute_sql("synthetic", "synthetic", None, "retail-facts.sql", {}, dedicated_views=True)
            assert all(batch.startswith("ALTER VIEW ") for batch in release.batches if "VIEW curated." in batch)
        else:
            assert all(batch.startswith("CREATE OR ALTER VIEW ") for batch in views)

        for scope in (None, "South", "North"):
            with sqlite3.connect(":memory:") as conn:
                conn.executescript(sources)
                if scope:
                    for table, column in (("orders", "region"), ("returns", "region"),
                                          ("customers", "region"), ("regions", "region_name")):
                        # Simulate the caller-visible input rows given by native RLS or the restricted views.
                        conn.execute(f"DELETE FROM {table} WHERE {column} <> ?", (scope,))
                for statement in views:
                    sql = statement.replace("CREATE OR ALTER", "CREATE").replace("curated.", "").replace("COUNT_BIG", "COUNT")
                    conn.execute(sql)
                totals = conn.execute("""
                    SELECT COUNT(*), SUM(order_amount), SUM(refund_amount),
                           SUM(net_amount), SUM(returned_flag), SUM(return_count)
                    FROM order_facts
                """).fetchone()
                assert totals == {
                    None: (3, 380, 45, 335, 2, 3),
                    "South": (2, 180, 25, 155, 1, 2),
                    "North": (1, 200, 20, 180, 1, 1),
                }[scope]
                events = conn.execute("SELECT return_id, reason, region, category, segment, country FROM return_facts ORDER BY return_id").fetchall()
                assert [event[0] for event in events] == {None: [101, 102, 103], "South": [101, 102], "North": [103]}[scope]
                assert all(event[1] == "Damaged" for event in events)
                assert all(event[2] == scope for event in events) if scope else {event[2] for event in events} == {"South", "North"}
                distinct_orders = conn.execute("""
                    SELECT COUNT(*), COUNT(DISTINCT order_id)
                    FROM return_facts WHERE reason = 'Damaged' AND return_date >= '2026-11-01'
                """).fetchone()
                assert distinct_orders == {None: (3, 2), "South": (2, 1), "North": (1, 1)}[scope]
                buyer_count = conn.execute("SELECT COUNT(DISTINCT customer_id) FROM orders").fetchone()
                assert buyer_count == {None: (2,), "South": (1,), "North": (1,)}[scope]
                assert "order_amount" not in {column[1] for column in conn.execute("PRAGMA table_info(return_facts)")}
                for view in ("order_facts", "return_facts"):
                    assert "customer_id" not in {column[1] for column in conn.execute(f"PRAGMA table_info({view})")}


def test_seed_rejects_non_unique_dimension_keys_and_cross_region_returns():
    from copy import deepcopy

    import pytest

    from synapse.retail import generate, validate_retail

    baseline = generate()
    duplicate = deepcopy(baseline)
    duplicate["regions"].append({**duplicate["regions"][0], "region_id": 500})
    with pytest.raises(ValueError, match="region_name"):
        validate_retail(duplicate)
    duplicate = deepcopy(baseline)
    duplicate["customers"].append(dict(duplicate["customers"][0]))
    with pytest.raises(ValueError, match="customer_id"):
        validate_retail(duplicate)
    bad_return = deepcopy(baseline)
    returned = bad_return["returns"][0]
    returned["region"] = "North" if returned["region"] != "North" else "South"
    with pytest.raises(ValueError, match="return must match"):
        validate_retail(bad_return)
