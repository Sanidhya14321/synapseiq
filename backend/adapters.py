"""Fixture and Azure implementations of the catalog and execution boundaries."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
from urllib.parse import quote, urlparse

import httpx
import sqlglot

from backend.auth import PolicyError, require
from mcp_server.catalog import sql_name
from mcp_server.relationships import JOIN_KEYS, RETAIL_VIEWS


FIXTURES = Path(__file__).resolve().parents[1] / "mcp_server" / "fixtures"


PROFILE_LIMIT = 25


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

    def discover(self, workspace, conn=None):
        path = Path(os.environ.get("SYNAPSEIQ_FIXTURE_CATALOG", FIXTURES / "catalog.json"))
        catalog = json.loads(path.read_text()).get(workspace, {"datasets": [], "models": []})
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
            stmt = sqlglot.transpile(plan.sql, read="tsql", write="sqlite")[0]
            return [dict(row) for row in conn.execute(stmt, plan.params).fetchmany(plan.limit)]

    def explain(self, workspace, principal, plan):
        """Plan-based scan estimate before execution: SQLite EXPLAIN QUERY PLAN plus real row counts.

        Full scans in one query multiply (worst-case nested loop); indexed searches add their table size.
        """
        with closing(self._materialize(workspace)) as conn:
            stmt = sqlglot.transpile(plan.sql, read="tsql", write="sqlite")[0]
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
            if match.group(1) == "SCAN":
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


SQL_TYPES = {
    "tinyint": "integer", "smallint": "integer", "int": "integer", "bigint": "integer",
    "decimal": "number", "numeric": "number", "float": "number", "real": "number",
    "money": "number", "smallmoney": "number", "bit": "boolean", "date": "date",
    "datetime": "datetime", "datetime2": "datetime", "datetimeoffset": "datetime",
    "smalldatetime": "datetime", "char": "string", "varchar": "string", "nchar": "string",
    "nvarchar": "string", "uniqueidentifier": "string",
}


class Azure:
    mode = "azure"

    def __init__(self, config):
        from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
        import pyodbc

        self.config = config
        self.credential = DefaultAzureCredential(
            exclude_interactive_browser_credential=True,
            managed_identity_client_id=os.environ.get("SYNAPSEIQ_MANAGED_IDENTITY_CLIENT_ID"),
        )
        workload_id = os.environ.get("SYNAPSEIQ_SQL_WORKLOAD_MI_CLIENT_ID")
        self.workload_credential = ManagedIdentityCredential(client_id=workload_id) if workload_id else None
        self.http = httpx.Client(timeout=20, follow_redirects=False)
        self.pyodbc = pyodbc
        pyodbc.pooling = False

    def token(self, scope):
        return self.credential.get_token(scope).token

    def connection(self, workspace, principal=None):
        config = self.config[workspace]
        scope = "https://database.windows.net/.default"
        if principal and principal.user:
            from azure.identity import OnBehalfOfCredential

            secret = os.environ.get("SYNAPSEIQ_OBO_CLIENT_SECRET")
            require(secret and principal.assertion, 503, "delegation_unavailable",
                    "Delegated SQL access is unavailable for this user.")
            with OnBehalfOfCredential(
                tenant_id=os.environ["SYNAPSEIQ_ENTRA_TENANT"],
                client_id=os.environ["SYNAPSEIQ_OBO_CLIENT_ID"],
                client_secret=secret,
                user_assertion=principal.assertion,
            ) as delegated:
                token = delegated.get_token(scope).token
        elif principal:
            require(self.workload_credential is not None and principal.actor in config.get("sql_workload_actors", []),
                    403, "service_sql_unavailable", "This service identity has no SQL workload access.")
            token = self.workload_credential.get_token(scope).token
        else:
            token = self.token(scope)
        targets = config.get("sql_targets", [])
        require(len(targets) <= 1, 503, "configuration_error", "Configure one SQL database for each workspace entry.")
        target = targets[0] if targets else {}
        host = config.get("sql_host", target.get("endpoint"))
        database = config.get("database", target.get("database"))
        require(isinstance(host, str) and re.fullmatch(r"[a-z0-9-]+\.sql\.azuresynapse\.net", host) and sql_name(database),
                500, "configuration_error", "Invalid Synapse SQL configuration.")
        passwordless = token.encode("utf-16-le")
        conn = self.pyodbc.connect(
            f"DRIVER={{ODBC Driver 18 for SQL Server}};SERVER=tcp:{host},1433;DATABASE={database};"
            "Encrypt=yes;TrustServerCertificate=no;ApplicationIntent=ReadOnly;",
            attrs_before={1256: struct.pack("<I", len(passwordless)) + passwordless}, timeout=10,
            autocommit=True,
        )
        conn.timeout = min(config.get("query_timeout", 60), 60)
        return conn

    def discover(self, workspace, conn=None):
        config = self.config[workspace]
        schemas = config["allowed_schemas"]
        markers = ",".join("?" for _ in schemas)
        statement = f"""
            SELECT t.TABLE_SCHEMA, t.TABLE_NAME, c.COLUMN_NAME, c.DATA_TYPE, o.modify_date
            FROM INFORMATION_SCHEMA.TABLES t
            JOIN INFORMATION_SCHEMA.COLUMNS c
              ON t.TABLE_SCHEMA=c.TABLE_SCHEMA AND t.TABLE_NAME=c.TABLE_NAME
            LEFT JOIN sys.schemas s ON s.name=t.TABLE_SCHEMA
            LEFT JOIN sys.objects o ON o.schema_id=s.schema_id AND o.name=t.TABLE_NAME
            WHERE t.TABLE_SCHEMA IN ({markers})
            ORDER BY t.TABLE_SCHEMA, t.TABLE_NAME, c.ORDINAL_POSITION
        """
        with closing(self.connection(workspace)) as conn:
            cursor = conn.cursor()
            rows = cursor.execute(statement, *schemas).fetchmany(50_001)
            require(len(rows) <= 50_000, 503, "catalog_limit", "Workspace catalog exceeds the configured capacity.")
            descriptions = config.get("descriptions", {})
            if config.get("read_extended_properties"):
                for schema, table, column, description in cursor.execute(f"""
                    SELECT s.name,o.name,c.name,CAST(p.value AS nvarchar(1000))
                    FROM sys.extended_properties p
                    JOIN sys.objects o ON p.major_id=o.object_id AND p.class=1
                    JOIN sys.schemas s ON s.schema_id=o.schema_id
                    LEFT JOIN sys.columns c ON c.object_id=o.object_id AND c.column_id=p.minor_id
                    WHERE p.name='MS_Description' AND s.name IN ({markers})
                """, *schemas):
                    key = f"{schema}.{table}" + (f".{column}" if column else "")
                    descriptions = {**descriptions, key: descriptions.get(key, description)}
        datasets = {}
        for schema, table, column, sql_type, modified in rows:
            if sql_type not in SQL_TYPES:
                continue
            key = f"{schema}.{table}"
            dataset = datasets.setdefault(key, {"schema": schema, "name": table, "columns": [],
                                                "modified_at": modified.isoformat() if modified else None,
                                                "description": descriptions.get(key, "")})
            dataset["columns"].append({"name": column, "type": SQL_TYPES[sql_type],
                                       "description": descriptions.get(f"{key}.{column}", "")})
        if manifest := config.get("model_manifest_blob"):
            self._endpoint(manifest, ".blob.core.windows.net")
            response = self.http.get(manifest, headers={"Authorization": "Bearer " + self.token(
                "https://storage.azure.com/.default"), "x-ms-version": "2023-11-03"})
            response.raise_for_status()
            require(len(response.content) <= 1_000_000, 503, "catalog_limit", "Registry manifest is too large.")
            models = response.json()["models"]
        elif config.get("function_url"):
            response = self.function(workspace, "GET", "/api/models")
            response.raise_for_status()
            registered = {}
            for model in response.json()["models"]:
                signature = model["signature"]
                registered[model["model_id"]] = {
                    "id": model["model_id"], "name": model["model_id"].split("/")[-1],
                    "version": model["model_version"], "features": signature["inputs"],
                    "score_columns": list(signature["outputs"]), "trained_at": model["trained_at"],
                }
            models = list(registered.values())
        elif path := config.get("model_manifest_file"):
            models = json.loads(Path(path).read_text())["models"]
        else:
            models = config.get("models", [])
        return {"datasets": list(datasets.values()), "models": models}

    @staticmethod
    def _endpoint(url, suffix):
        parsed = urlparse(url)
        require(parsed.scheme == "https" and parsed.hostname and parsed.hostname.endswith(suffix)
                and not (parsed.username or parsed.password or parsed.port or parsed.query or parsed.fragment),
                500, "configuration_error", "Invalid Azure service endpoint.")
        return url.rstrip("/")

    def explain(self, workspace, principal, plan):
        # Synapse serverless has no estimated-plan API through this driver; configured scan-cost
        # bounds (scan_estimates_usd, max_query_cost_usd) remain the pre-execution control.
        return {"rows_scanned": None, "full_scans": [], "plan": []}

    def query(self, workspace, principal, plan):
        with closing(self.connection(workspace, principal)) as conn:
            cursor = conn.cursor()
            cursor.execute(plan.sql, *plan.params)
            columns = [field[0] for field in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchmany(plan.limit)]

    def score(self, workspace, principal, model, rows, correlation):
        if self.config[workspace].get("function_url"):
            response = self.function(workspace, "POST", "/api/predict", json={
                "workspace_id": workspace, "actor": principal.actor, "correlation_id": correlation,
                "model_id": model["id"], "model_version": model["version"], "rows": rows,
            })
            response.raise_for_status()
            return response.json()["predictions"]
        key = model["id"]
        config = self.config[workspace].get("scoring", {}).get(key)
        require(config and str(config.get("version")) == str(model.get("version")),
                503, "scoring_unavailable", "A matching scoring endpoint is unavailable.")
        endpoint = self._endpoint(config["uri"], ".inference.ml.azure.com")
        response = self.http.post(endpoint, json={"input_data": {"columns": list(model["features"]),
                                  "data": [[row[name] for name in model["features"]] for row in rows]}},
                                  headers={"Authorization": "Bearer " + self.token("https://ml.azure.com/.default")})
        response.raise_for_status()
        content = response.json()
        return content["predictions"] if isinstance(content, dict) else content

    def function(self, workspace, method, route, **kwargs):
        config = self.config[workspace]
        endpoint = self._endpoint(config["function_url"], ".azurewebsites.net")
        return self.http.request(method, endpoint + route, headers={"Authorization": "Bearer " + self.token(
            config["function_audience"].rstrip("/") + "/.default")}, **kwargs)

    def _synapse(self, workspace, method, route, version, **kwargs):
        endpoint = self._endpoint(self.config[workspace]["dev_endpoint"], ".dev.azuresynapse.net")
        response = self.http.request(method, endpoint + route, params={"api-version": version},
                                     headers={"Authorization": "Bearer " + self.token(
                                         "https://dev.azuresynapse.net/.default")}, **kwargs)
        return response

    def submit(self, workspace, operation, arguments, job_id, correlation, actor):
        if operation["kind"] in {"writeback", "pipeline_author"}:
            route = "/api/writeback" if operation["kind"] == "writeback" else "/api/pipelines"
            response = self.function(workspace, "POST", route, json={
                **arguments, "workspace_id": workspace, "actor": actor,
                "correlation_id": correlation, "operation_id": job_id,
            })
            response.raise_for_status()
            content = response.json()
            return {"status": "succeeded", "source_run_id": content["source_run_id"],
                    "result": {key: content[key] for key in ("object", "pipeline", "trigger", "state") if key in content}}
        if operation["kind"] == "function":
            response = self.function(workspace, "POST", "/api/jobs", json={
                "workspace_id": workspace, "actor": actor, "correlation_id": correlation,
                "job_id": job_id, "operation": operation["target"], "parameters": arguments,
            })
            response.raise_for_status()
            return self._function_job(response.json())
        if operation["kind"] == "notebook":
            route = "/notebooks/runs/" + quote(job_id, safe="")
            payload = {"notebook": operation["target"], "sparkPool": self.config[workspace]["spark_pool"],
                       "parameters": {name: {"type": "String", "value": str(value)} for name, value in
                                      {**arguments, "synapseiq_job_id": job_id,
                                       "correlation_id": correlation}.items()}}
            found = self._synapse(workspace, "GET", route, "2022-03-01-preview")
            if found.status_code == 404:
                response = self._synapse(workspace, "PUT", route, "2022-03-01-preview", json=payload)
                if response.status_code != 409:
                    response.raise_for_status()
            else:
                found.raise_for_status()
            return {"source_run_id": job_id, "status": "queued"}
        route = "/pipelines/" + quote(operation["target"], safe="") + "/createRun"
        marker = operation.get("idempotency_parameter", "job_id")
        response = self._synapse(workspace, "POST", route, "2020-12-01", json={
            **arguments, marker: job_id, "correlation_id": correlation, "actor": actor
        })
        response.raise_for_status()
        return {"source_run_id": response.json()["runId"], "status": "queued"}

    def job(self, workspace, operation, job_id, source_run_id):
        if operation["kind"] in {"writeback", "pipeline_author"}:
            return {"source_run_id": source_run_id, "status": "submission_unknown"}
        if operation["kind"] == "function":
            response = self.function(workspace, "GET", "/api/jobs/" + quote(job_id, safe=""))
            if response.status_code == 404:
                return {"source_run_id": None, "status": "submission_unknown"}
            response.raise_for_status()
            return self._function_job(response.json())
        if operation["kind"] == "notebook":
            response = self._synapse(workspace, "GET", "/notebooks/runs/" + quote(job_id, safe=""),
                                     "2022-03-01-preview")
            response.raise_for_status()
            status = response.json().get("result", response.json()).get("runStatus", "unknown")
            return {"status": self._status(status), "source_run_id": job_id}
        if not source_run_id:
            from datetime import datetime, timedelta, timezone

            stamp = datetime.now(timezone.utc)
            body = {"lastUpdatedAfter": (stamp - timedelta(days=7)).isoformat(),
                    "lastUpdatedBefore": stamp.isoformat(),
                    "filters": [{"operand": "PipelineName", "operator": "Equals", "values": [operation["target"]]}]}
            for _ in range(20):
                response = self._synapse(workspace, "POST", "/queryPipelineRuns", "2020-12-01", json=body)
                response.raise_for_status()
                runs = response.json()
                for run in runs["value"]:
                    if run.get("parameters", {}).get(operation.get("idempotency_parameter", "job_id")) == job_id:
                        return {"status": self._status(run["status"]), "source_run_id": run["runId"]}
                if not runs.get("continuationToken"):
                    break
                body["continuationToken"] = runs["continuationToken"]
            return {"status": "submission_unknown", "source_run_id": None}
        response = self._synapse(workspace, "GET", "/pipelineruns/" + quote(source_run_id, safe=""), "2020-12-01")
        response.raise_for_status()
        return {"status": self._status(response.json()["status"]), "source_run_id": source_run_id}

    @classmethod
    def _function_job(cls, body):
        result = {"source_run_id": body.get("source_run_id"), "status": cls._status(body["state"])}
        if body.get("result") is not None:
            result["result"] = body["result"]
        return result

    @staticmethod
    def _status(raw):
        state = raw.lower()
        return {"inprogress": "running", "starting": "queued", "queued": "queued", "running": "running",
                "cancelled": "cancelled", "canceled": "cancelled", "succeeded": "succeeded",
                "failed": "failed", "published": "succeeded", "publishing": "running", "submitting": "submitting", "submission_unknown": "submission_unknown"}.get(state, "unknown")
