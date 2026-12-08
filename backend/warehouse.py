"""PostgreSQL warehouse adapter: governed tools over a real database, no cloud account needed.

Selected by SYNAPSEIQ_WAREHOUSE_URL (postgresql://user@host/db). Tables are discovered from
information_schema in the configured schemas (SYNAPSEIQ_WAREHOUSE_SCHEMAS, default "curated,landing_views").
Descriptions, reviewed view definitions and models come from the catalog metadata file
(SYNAPSEIQ_FIXTURE_CATALOG, rows optional); PII, row scope and grants still come from the workspace
manifest and are enforced by the backend before SQL reaches this adapter.

Reviewed views (catalog `view` definitions and Curator-published views) stay governed definitions:
each query expands them into subqueries, so a released view is served without DDL rights on the database.
Every statement runs in a READ ONLY transaction with a statement timeout; use a read-only role in the URL.
"""
from __future__ import annotations

import datetime as dt
import decimal
import json
import os
import threading
import time
from pathlib import Path

import psycopg
import sqlglot
from sqlglot import exp

from backend.adapters import FIXTURES, PROFILE_LIMIT, Fixture
from mcp_server.catalog import sql_name

TYPES = {"smallint": "integer", "integer": "integer", "bigint": "integer", "numeric": "number", "real": "number",
         "double precision": "number", "boolean": "boolean", "date": "date",
         "timestamp without time zone": "datetime", "timestamp with time zone": "datetime"}


def _plain(value):
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


class Warehouse(Fixture):
    mode = "database"
    CACHE_SECONDS = 30

    def __init__(self, url: str, schemas: list[str] | None = None, timeout_ms: int = 30_000,
                 tables: list[str] | None = None):
        self.url = url
        # Single tables shared from schemas that are otherwise not exposed (owner-approved "unlock" requests).
        self.tables = [t for t in (tables or []) if "." in t]
        self.schemas = schemas or [s.strip() for s in os.environ.get(
            "SYNAPSEIQ_WAREHOUSE_SCHEMAS", "curated,landing_views").split(",") if sql_name(s.strip())]
        self.timeout_ms = int(os.environ.get("SYNAPSEIQ_WAREHOUSE_TIMEOUT_MS", timeout_ms))
        self._cache: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def connect(self):
        conn = psycopg.connect(self.url, autocommit=False, connect_timeout=5)
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute(f"SET LOCAL statement_timeout = {int(self.timeout_ms)}")
        return conn

    # Discovery -------------------------------------------------------------------------------------------
    def forget(self, workspace):
        """Drop cached discovery so the next read rescans the database (owner-requested rebuilds)."""
        with self._lock:
            self._cache.clear()  # a connected database's adapter serves one workspace (cache keys may be route ids)

    def _metadata(self, workspace):
        path = Path(os.environ.get("SYNAPSEIQ_FIXTURE_CATALOG", FIXTURES / "catalog.json"))
        return json.loads(path.read_text()).get(workspace, {"datasets": [], "models": []})

    def _tables(self, workspace):
        with self._lock:
            hit = self._cache.get(workspace)
            if hit and time.monotonic() - hit[0] < self.CACHE_SECONDS:
                return hit[1]
        meta = {f"{d['schema']}.{d['name']}": d for d in self._metadata(workspace)["datasets"]}
        tables: dict[str, dict] = {}
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = ANY(%s) OR table_schema || '.' || table_name = ANY(%s) "
                "ORDER BY table_schema, table_name, ordinal_position",
                (self.schemas, self.tables)).fetchall()
            for schema, name, column, kind in rows:
                if not (sql_name(schema) and sql_name(name) and sql_name(column)):
                    continue
                key = f"{schema}.{name}"
                info = meta.get(key, {})
                entry = tables.setdefault(key, {"schema": schema, "name": name,
                                                "description": info.get("description", f"{key} in the warehouse"),
                                                "columns": [], **({"event_only": True} if info.get("event_only") else {})})
                entry["columns"].append({"name": column, "type": TYPES.get(kind, "string")})
            for key, dataset in tables.items():  # value profiles for planner filters (PII is dropped later)
                for column in dataset["columns"]:
                    if column["type"] != "string":
                        continue
                    values = conn.execute(
                        f'SELECT "{column["name"]}" FROM "{dataset["schema"]}"."{dataset["name"]}" '
                        f'WHERE "{column["name"]}" IS NOT NULL GROUP BY 1 LIMIT {PROFILE_LIMIT + 1}').fetchall()
                    if values and len(values) <= PROFILE_LIMIT:
                        column["profile"] = sorted(str(v[0]) for v in values)
        catalog = {"datasets": list(tables.values()), "models": self._metadata(workspace).get("models", [])}
        for dataset in self._metadata(workspace)["datasets"]:
            if dataset.get("view"):
                catalog["datasets"].append({key: value for key, value in dataset.items() if key != "rows"})
        with self._lock:
            self._cache[workspace] = (time.monotonic(), catalog)
        return catalog

    def _source_catalog(self, workspace):
        catalog = json.loads(json.dumps(self._tables(workspace)))
        for dataset in catalog["datasets"]:
            for column in dataset["columns"]:
                if "profile" in column:
                    column["values"] = column.pop("profile")
        return catalog

    # Execution -------------------------------------------------------------------------------------------
    def _expand(self, workspace, sql: str) -> str:
        views = {f"{d['schema']}.{d['name']}": d["view"] for d in self.discover(workspace)["datasets"] if d.get("view")}
        tree = sqlglot.parse_one(sql, read="tsql")
        for _ in range(8):  # views may reference views; bounded depth
            changed = False
            for table in list(tree.find_all(exp.Table)):
                name = f"{table.db}.{table.name}" if table.db else table.name
                if name in views:
                    subquery = sqlglot.parse_one(views[name], read="tsql").subquery(table.alias_or_name)
                    table.replace(subquery)
                    changed = True
            if not changed:
                break
        return tree.sql(dialect="postgres")

    def query(self, workspace, principal, plan):
        sql = self._expand(workspace, plan.sql)
        with self.connect() as conn, conn.cursor() as cursor:
            cursor.execute(sql, plan.params)
            names = [column.name for column in cursor.description]
            return [{name: _plain(value) for name, value in zip(names, row)} for row in cursor.fetchmany(plan.limit)]

    def explain(self, workspace, principal, plan):
        """Worst-case rows touched, from the EXPLAIN plan tree: nested loops multiply, hash/merge joins add,
        equality index lookups cost their matches, range scans cost the relation (same rules as the fixture)."""
        sql = self._expand(workspace, plan.sql)
        with self.connect() as conn:
            (document,), = conn.execute("EXPLAIN (FORMAT JSON) " + sql, plan.params).fetchall()
            sizes = dict(conn.execute(
                "SELECT n.nspname || '.' || c.relname, GREATEST(c.reltuples, 0)::bigint FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = ANY(%s)", (self.schemas,)).fetchall())
        scans, steps = [], []

        def relation(node):
            return f"{node['Schema']}.{node['Relation Name']}" if "Schema" in node else node.get("Relation Name", "")

        def cost(node):
            kind = node["Node Type"]
            steps.append(f"{kind} {relation(node)}".strip())
            children = [cost(child) for child in node.get("Plans", [])]
            if kind == "Seq Scan":
                scans.append(relation(node))
                return max(1, sizes.get(relation(node), node.get("Plan Rows", 1)))
            if kind in {"Index Scan", "Index Only Scan", "Bitmap Index Scan"}:
                condition = node.get("Index Cond", "")
                ranged = any(op in condition for op in ("<", ">")) or not condition
                return max(1, sizes.get(relation(node), 1) if ranged else node.get("Plan Rows", 1))
            if kind == "Nested Loop" and len(children) == 2:
                return children[0] * children[1]
            return max(1, sum(children)) if children else max(1, node.get("Plan Rows", 1))

        total = cost(document[0]["Plan"])
        return {"rows_scanned": total, "full_scans": scans, "plan": steps[:20]}
