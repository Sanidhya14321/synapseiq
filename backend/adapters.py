"""In-memory catalog and execution boundary for local and test runs (PostgreSQL: backend/warehouse.py)."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sqlglot

from backend.auth import PolicyError, require
from mcp_server.catalog import sql_name
from mcp_server.relationships import JOIN_KEYS, RETAIL_VIEWS


FIXTURES = Path(__file__).resolve().parents[1] / "mcp_server" / "fixtures"


PROFILE_LIMIT = 25


def _trunc(value, unit):
    """DATE_TRUNC with PostgreSQL semantics for SQLite (weeks start Monday); ISO date of the bucket start."""
    from datetime import date, timedelta
    if value is None:
        return None
    day = date.fromisoformat(str(value)[:10])
    unit = unit.lower()
    if unit == "week":
        day -= timedelta(days=day.weekday())
    elif unit == "month":
        day = day.replace(day=1)
    elif unit == "quarter":
        day = day.replace(month=3 * ((day.month - 1) // 3) + 1, day=1)
    elif unit == "year":
        day = day.replace(month=1, day=1)
    return day.isoformat()


def sqlite_sql(sql):
    """T-SQL plan -> SQLite, mapping DATETRUNC (typed time_grain) to the registered synapseiq_trunc function."""
    tree = sqlglot.parse_one(sql, read="tsql")
    for node in list(tree.find_all(sqlglot.exp.TimestampTrunc, sqlglot.exp.DateTrunc)):
        node.replace(sqlglot.exp.Anonymous(this="synapseiq_trunc", expressions=[
            node.this, sqlglot.exp.Literal.string(node.args["unit"].name)]))
    return tree.sql(dialect="sqlite")


def profile_values(dataset):
    """Attach distinct values to low-cardinality text columns (WrenAI-style value profiling)."""
    rows = dataset.get("rows") or []
    for index, column in enumerate(dataset.get("columns", [])):
        if column.get("type") != "string" or column.get("pii") or not rows:
            continue
        values = {row[index] for row in rows if isinstance(row, list) and index < len(row) and isinstance(row[index], str)}
        if values and len(values) <= PROFILE_LIMIT:
            column["values"] = sorted(values)


class Fixture:
    mode = "fixture"

    def _source_catalog(self, workspace):
        path = Path(os.environ.get("SYNAPSEIQ_FIXTURE_CATALOG", FIXTURES / "catalog.json"))
        return json.loads(path.read_text()).get(workspace, {"datasets": [], "models": []})

    def discover(self, workspace, conn=None):
        catalog = self._source_catalog(workspace)
        states = {record["id"]: record["data"]["published"] for record in
                  self.store.records(workspace, "fixture_publications", latest=True, limit=200, conn=conn)}
        catalog["datasets"] = [dataset for dataset in catalog["datasets"] if not dataset.get("event_only") or
                               states.get(f"{dataset['schema']}.{dataset['name']}", False)]
        available = {f"{item['schema']}.{item['name']}" for item in catalog["datasets"]}
        if not JOIN_KEYS.keys() <= available:
            catalog["datasets"] = [item for item in catalog["datasets"]
                                   if f"{item['schema']}.{item['name']}" not in RETAIL_VIEWS]
            available -= RETAIL_VIEWS.keys()
        for dataset in catalog["datasets"]:
            profile_values(dataset)
        overlays = self.store.records(workspace, "fixture_objects", latest=True, limit=200, conn=conn)
        catalog["datasets"].extend(row["data"]["view"] for row in overlays
                                   if row["data"]["view"] and row["data"]["view"]["definition"]["source"] in available)
        return catalog

    def apply_fixture_event(self, workspace, conn, event, actor, config, previous):
        if event["event_type"] in {"dataset.published", "dataset.updated", "dataset.removed",
                                    "dataset_updated", "dataset_removed"}:
            name = event.get("object_id")
            before = self.store.record(conn, workspace, "fixture_publications", name) if name else None
            if name:
                occurred = event.get("occurred_at", 0)
                if not before or occurred >= before["data"]["occurred_at"]:
                    self.store.put(conn, workspace, "fixture_publications", name, actor, event["correlation_id"],
                                   {"published": not event["event_type"].endswith("removed"), "occurred_at": occurred},
                                   before["version"] if before else None)
            return

        from mcp_server.fixture_view import build_fixture_view

        name = event.get("object_id")
        require(name and re.fullmatch(r"copilot_views\.v_[a-zA-Z0-9_]{1,100}", name),
                422, "invalid_definition", "Invalid fixture view.")
        before = self.store.record(conn, workspace, "fixture_objects", name)
        view = None
        if event["event_type"] == "fixture.view_published":
            view = build_fixture_view(workspace, name, event["definition"], previous["datasets"], event)
            if event.get("release"):
                view["release"] = {key: event["release"].get(key) for key in ("proposal_id", "rehearsal_id")}
        self.store.put(conn, workspace, "fixture_objects", name, actor, event["correlation_id"],
                       {"view": view}, before["version"] if before else None)

    def query(self, workspace, principal, plan):
        with closing(self._materialize(workspace)) as conn:
            stmt = sqlite_sql(plan.sql)
            return [dict(row) for row in conn.execute(stmt, plan.params).fetchmany(plan.limit)]

    def explain(self, workspace, principal, plan):
        """Plan-based scan estimate before execution: SQLite EXPLAIN QUERY PLAN plus real row counts.

        Full scans in one query multiply (worst-case nested loop); indexed searches add their table size.
        """
        with closing(self._materialize(workspace)) as conn:
            stmt = sqlite_sql(plan.sql)
            steps = [row["detail"] for row in conn.execute("EXPLAIN QUERY PLAN " + stmt, plan.params)]
            sizes = {}
            for schema, name in conn.execute(
                    "SELECT schema, name FROM pragma_table_list WHERE type IN ('table','view') "
                    "AND schema NOT IN ('main','temp') AND name NOT LIKE 'sqlite_%'").fetchall():
                sizes[f"{schema}.{name}"] = conn.execute(f'SELECT COUNT(*) FROM "{schema}"."{name}"').fetchone()[0]
        aliases = {}
        for table in sqlglot.parse_one(plan.sql, read="tsql").find_all(sqlglot.exp.Table):
            qualified = f"{table.db}.{table.name}" if table.db else table.name
            aliases[table.alias_or_name] = aliases[qualified] = qualified
        scans, searched = [], 0
        for step in steps:
            match = re.match(r"(SCAN|SEARCH) (?:TABLE )?([\w.]+)", step)
            name = aliases.get(match.group(2), match.group(2)) if match else None
            if name not in sizes:
                continue
            # Only equality index lookups are cheap; a range search inside a join still multiplies.
            ranged = match.group(1) == "SEARCH" and re.search(r"[<>]", step)
            if match.group(1) == "SCAN" or ranged:
                scans.append(name)
            else:
                searched += sizes[name]
        work = 1
        for name in scans:
            work *= max(1, sizes[name])
        return {"rows_scanned": (work if scans else 0) + searched, "full_scans": scans, "plan": steps[:20]}

    def _materialize(self, workspace):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.create_function("synapseiq_trunc", 2, _trunc, deterministic=True)
        schemas = set()
        views = []
        for dataset in self.discover(workspace)["datasets"]:
            schema, name = dataset["schema"], dataset["name"]
            if not sql_name(schema) or not sql_name(name) or schema in {"main", "temp"}:
                continue
            if schema not in schemas:
                conn.execute(f'ATTACH DATABASE ":memory:" AS "{schema}"')
                schemas.add(schema)
            source = f'"{schema}"."{name}"'
            if dataset.get("view"):
                views.append((source, dataset["view"]))
                continue
            columns = dataset["columns"]
            if not all(sql_name(c["name"]) for c in columns):
                continue
            definition = ", ".join(
                '"' + c["name"] + '" ' + {
                    "integer": "INTEGER", "number": "REAL", "boolean": "INTEGER"
                }.get(c["type"], "TEXT") for c in columns
            )
            conn.execute(f"CREATE TABLE {source} ({definition})")
            placeholders = ", ".join("?" for _ in columns)
            conn.executemany(f"INSERT INTO {source} VALUES ({placeholders})", dataset.get("rows", []))
            # Index join keys as a warehouse would, so plan estimates are not worst-case nested loops.
            for column in JOIN_KEYS.get(f"{schema}.{name}", ()):
                if any(c["name"] == column for c in columns):
                    conn.execute(f'CREATE INDEX "{schema}"."ix_{name}_{column}" ON "{name}" ("{column}")')
        for name, stmt in views:
            definition = sqlglot.transpile(stmt, read="tsql", write="sqlite")[0]
            conn.execute(f"CREATE TABLE {name} AS {definition}")
        conn.execute("PRAGMA query_only=ON")
        return conn

    def score(self, workspace, principal, model, rows, correlation):
        results = []
        for row in rows:
            amount = float(row.get("order_amount", 0))
            results.append({"score": round(min(0.99, max(0.01, amount / 500)), 4),
                            "return_probability": round(min(0.99, max(0.01, amount / 500)), 4)})
        return results

    def submit(self, workspace, operation, arguments, job_id, correlation, actor):
        return {"source_run_id": job_id, "status": "queued"}

    def job(self, workspace, operation, job_id, source_run_id):
        result = {"source_run_id": source_run_id or job_id, "status": "succeeded"}
        if operation["kind"] == "writeback":
            result["result"] = {"object": "curated.order_reviews", "state": "published"}
        if operation["kind"] == "pipeline_author":
            result["result"] = {"pipeline": f"approved_{job_id.replace('-', '')}", "state": "published"}
        if operation["target"] == "drift":
            result["result"] = {
                "psi": {"category": 0.31, "region": 0.02, "order_amount": 0.12},
                "threshold": 0.25, "drift_detected": True, "observed_rows": 8,
            }
        return result
