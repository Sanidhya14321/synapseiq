"""Actor-specific tool schemas and governed execution."""
from datetime import date, datetime, timezone
from decimal import Decimal
import logging
import math
import uuid

import httpx
from jsonschema import Draft202012Validator, FormatChecker

from backend.auth import PolicyError, identifier, require
from backend.records import scrub, scrub_text
from mcp_server.catalog import export, tool_slugs
from mcp_server.query import array, choice, compile_query, fallback, obj, public_columns, query_schema, value_schema
from storage.store import canonical, digest, now


logger = logging.getLogger("synapseiq.tools")


WORKSPACE_ROLES = ("reader", "operator", "curator", "evaluator")
KEY = {"type": "string", "minLength": 1, "maxLength": 128}
TERMINAL = {"succeeded", "failed", "cancelled"}
JOB_RESULT_KEYS = {
    "model_id", "model_version", "trained_at", "metrics", "training_rows", "psi", "threshold",
    "drift_detected", "observed_rows", "row_count", "object", "pipeline", "trigger", "state",
}


def public_job_result(result):
    return scrub({key: result[key] for key in JOB_RESULT_KEYS if key in result}) if isinstance(result, dict) else {}

APPROVAL_TTL = 20 * 60


def result_value(value):
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() and math.isfinite(float(value)) else None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, str):
        return scrub_text(value[:4000])
    if isinstance(value, (int, bool)) or value is None:
        return value
    return None


class Tools:
    def __init__(self, catalog, adapter, store, config):
        self.catalog, self.adapter, self.store, self.config = catalog, adapter, store, config

    def manifest(self, workspace, principal):
        grant = principal.access(workspace, *WORKSPACE_ROLES)
        config = self.config[workspace]
        datasets, models, revision, checked = self.catalog.view(workspace, grant)
        tools = {}

        def add(name, description, schema, entity=None, action=None):
            item = {"name": name, "description": description, "inputSchema": schema}
            if entity and "dataset_id" in entity:
                item.update(source=entity["id"], dataset_id=entity["dataset_id"],
                            untrusted_catalog_description=scrub_text(entity["description"]))
                if "row_grain" in entity:
                    item["row_grain"] = entity["row_grain"]
                if "source_dataset_ids" in entity:
                    item["source_dataset_ids"] = entity["source_dataset_ids"]
                if action == "query" and "reviewed_view" in entity:
                    item["reviewed_view"] = entity["reviewed_view"]
                # Profiled values span every row scope, so callers limited to a scope don't receive them.
                if action == "query" and not (grant.row_scopes and entity.get("row_scope_column")):
                    profiled = {column["name"]: column["values"] for column in entity.get("columns", [])
                                if column.get("values") and not column.get("pii")}
                    if profiled:
                        item["column_values"] = profiled
            if entity and "features" in entity:
                item["model_id"] = entity["id"]
                item["model_version"] = entity["version"]
            tools[name] = (item, entity, action)

        for key, slug in tool_slugs(datasets).items():
            dataset = datasets[key]
            add(f"describe_{slug}", f"Read the schema and freshness of {key}.", obj(), dataset, "describe")
            grain = dataset.get("row_grain")
            semantics = {"order": " One row per order, with returns already aggregated.",
                         "return_event": " One row per return event, with order and customer dimensions."}
            add(f"query_{slug}", f"Read or aggregate approved columns from {key}." + semantics.get(grain, ""),
                query_schema(dataset, config.get("max_rows", 1000)), dataset, "query")

        if grant.roles & {"sql", "evaluator"}:
            add("run_readonly_sql", "Run a bounded read-only SELECT against approved catalog sources.",
                obj({"sql": {"type": "string", "minLength": 1, "maxLength": 8000}}, ("sql",)), action="sql")
        operations = {name: operation for name, operation in config.get("operations", {}).items()
                      if grant.roles.intersection(operation["roles"])}
        for key, slug in tool_slugs(models).items():
            model = models[key]
            features = obj({field: value_schema(kind) for field, kind in model["features"].items()}, model["features"])
            props = {"rows": array(features, 100, 1)}
            constraints = [{"required": ["rows"]}]
            if model.get("batch_operation", "batch_score") in operations:
                props["table_ref"] = choice(datasets)
                constraints.append({"required": ["table_ref"]})
            add(f"predict_{slug}", f"Score rows or request approved batch scoring for {model['name']}.",
                {**obj(props), "oneOf": constraints}, model, "predict")
            if model.get("drift_operation", "drift") in operations:
                add(f"check_drift_{slug}", f"Request an approved drift check for {model['name']}.",
                    obj({"table_ref": choice(datasets)}, ("table_ref",)), model, "drift")
        for name, description, collection in (
            ("submit_spark_job", "Submit an approved Spark operation.", "spark_operations"),
            ("run_pipeline", "Run an approved published pipeline.", "pipeline_operations"),
            ("author_pipeline", "Submit an approved pipeline template operation.", "pipeline_authoring_operations"),
            ("write_back", "Run an approved write-back template.", "writeback_operations"),
        ):
            alternatives = []
            for operation in config.get(collection, []):
                if operation not in operations:
                    continue
                definitions = operations[operation]["parameters"]
                props = {param: choice(datasets) if kind == "dataset" else
                         choice(models) if kind == "model" else kind if isinstance(kind, dict) else value_schema(kind)
                         for param, kind in definitions.items()}
                alternatives.append(obj({"operation": {"const": operation},
                                         "parameters": obj(props, props)}, ("operation", "parameters")))
            if alternatives:
                add(name, description, {"type": "object", "oneOf": alternatives}, action="operation")
        if operations or "auditor" in grant.roles:
            add("get_job_status", "Read the status of a job submitted in this workspace.",
                obj({"job_id": KEY}, ("job_id",)), action="status")
        return tools, datasets, models, grant, revision, checked

    def list(self, workspace, principal):
        tools, _, _, _, revision, _ = self.manifest(workspace, principal)
        result = [value[0] for value in tools.values()]
        return {"workspace_id": workspace, "revision": digest([revision, result]), "tools": result}

    def _release(self, workspace, config, datasets):
        """Provenance of a protected reviewed view: the release and rehearsal that activated it."""
        from mcp_server.release import active_revision, protected
        for dataset in datasets:
            if protected(config, dataset["id"]):
                with self.store.transaction(workspace, "catalog") as conn:
                    record = self.store.record(conn, workspace, "fixture_objects", dataset["id"])
                    revision = active_revision(self.store, conn, workspace, dataset["id"])
                view = (record or {}).get("data", {}).get("view") or {}
                return {"release": {"artifact": dataset["id"], "revision": revision, **view.get("release", {})}}
        return {}

    def execute(self, workspace, principal, name, args, correlation, request_key, approval_id=None):
        grant = principal.access(workspace, *WORKSPACE_ROLES)
        maximum, per_tool = (480, 320) if "evaluator" in grant.roles else (60, 25)
        action_context = {}
        try:
            self.store.rate_limit(workspace, principal.actor, name, maximum, per_tool)
            data = self._execute(workspace, principal, name, args, correlation, request_key, approval_id, action_context)
        except PolicyError as exc:
            self._audit(workspace, principal, correlation, name, exc.code, **action_context)
            raise
        except Exception as exc:
            logger.warning("tool_source_failed", extra={"workspace": workspace, "tool": name,
                                                       "correlation_id": correlation,
                                                       "failure_type": type(exc).__name__})
            self._audit(workspace, principal, correlation, name, "source_unavailable", **action_context)
            raise PolicyError(503, "source_unavailable", "The requested source could not complete the operation.") from exc
        self._audit(workspace, principal, correlation, name, "ok", **action_context)
        return {"workspace_id": workspace, "actor": principal.actor, "correlation_id": correlation,
                "untrusted_content": True, **data}

    def _audit(self, workspace, principal, correlation, name, outcome, **context):
        with self.store.transaction(workspace) as conn:
            self.store.audit(conn, workspace, principal.actor, correlation,
                             action="tool_call", tool=name, outcome=outcome, **context)

    def _execute(self, workspace, principal, name, args, correlation, request_key, approval_id, audit):
        tools, datasets, models, grant, revision, checked = self.manifest(workspace, principal)
        require(name in tools, 403, "forbidden", "Tool is outside this identity's access.")
        spec, entity, action = tools[name]
        args = dict(args)
        embedded = args.pop("approval_id", None)
        if embedded is not None:
            require(not approval_id or approval_id == embedded, 422, "invalid_arguments", "Approval IDs disagree.")
            approval_id = embedded
        if approval_id is not None:
            identifier(approval_id)
        try:
            size = len(canonical(args))
        except (ValueError, RecursionError) as exc:
            raise PolicyError(422, "invalid_arguments", "Arguments contain an invalid value.") from exc
        require(size <= 64_000 and Draft202012Validator(
            spec["inputSchema"], format_checker=FormatChecker()).is_valid(args),
            422, "invalid_arguments", "Arguments do not match the tool schema.")
        config = self.config[workspace]
        if entity and "features" in entity:
            audit["model_id"] = entity["id"]
        if entity and "dataset_id" in entity:
            audit["dataset_ids"] = [entity["dataset_id"]]

        if action == "describe":
            checked_entity = export(entity)
            checked_entity["id"] = entity["dataset_id"]
            for column in checked_entity["columns"]:
                column.pop("pii", None)
            sources = self._sources(self._with_source_inputs([entity], datasets), checked)
            return {"dataset": scrub(checked_entity), "freshness": sources[0]["freshness"],
                    "catalog_checked_at": checked, "sources": sources, "lineage": sources}
        if action in {"query", "sql"}:
            plan = compile_query(entity, args, config, grant) if action == "query" else fallback(args["sql"], datasets, config, grant)
            source_entities = self._with_source_inputs(plan.datasets, datasets)
            audit.update(dataset_ids=[item["dataset_id"] for item in source_entities], sql_fingerprint=digest(plan.sql))
            if action == "query":
                audit["sql_template"] = plan.sql
            cost = self._query_cost(config, plan.datasets, datasets)
            scan = self._scan_estimate(workspace, principal, plan, config)
            if cost > config.get("approval_above_sql_usd", float("inf")):
                claimed, fresh = self._authorize(
                    workspace, principal, name, args, correlation, request_key, approval_id,
                    {"cost_usd": cost, "seconds": config.get("query_timeout", 60)}, [plan.sql, source_entities, grant.row_scopes],
                    "read")
                require(fresh, 409, "execution_consumed", "This approved query was already started.")
                audit["approval_id"] = claimed["id"]
            rows = self.adapter.query(workspace, principal, plan)
            safe = [{key: result_value(value) for key, value in row.items()} for row in rows][:plan.limit]
            require(len(canonical(safe)) <= config.get("max_result_bytes", 2_000_000),
                    422, "result_too_large", "Request fewer rows or columns.")
            sources = self._sources(source_entities, checked)
            return {"rows": safe, "row_count": len(safe), "sql": scrub_text(plan.sql),
                    "dataset_ids": audit["dataset_ids"], "dataset_id": audit["dataset_ids"][0],
                    "source": [item["id"] for item in plan.datasets], "source_run_id": plan.datasets[0]["lineage"].get("source_run_id"), "sources": sources, "lineage": sources,
                    "freshness": sources[0]["freshness"], "catalog_checked_at": checked,
                    "estimate": {"cost_usd": cost, **scan}, "policy": self._applied_policy(plan, grant, len(rows)),
                    **self._release(workspace, config, plan.datasets)}
        if action == "status":
            result = self.job_status(workspace, principal, args["job_id"], correlation)
            audit["job_id"] = args["job_id"]
            audit["source_run_id"] = result.get("source_run_id")
            return result
        if action == "predict" and "rows" in args:
            cost = round(config.get("realtime_prediction_per_row_usd", 0) * len(args["rows"]), 6)
            require(0 <= cost <= config.get("budget_per_action_usd", 10),
                    422, "budget_exceeded", "Estimated cost exceeds the workspace action limit.")
            region = grant.row_scopes.get("region")
            if region and "region" in entity["features"]:
                require(all(row.get("region") == region for row in args["rows"]), 403,
                        "row_scope", "Prediction rows are outside this identity's scope.")
            rows = self.adapter.score(workspace, principal, entity, args["rows"], correlation)
            require(isinstance(rows, list) and len(rows) == len(args["rows"])
                    and all(isinstance(row, dict) and set(entity["score_columns"]) <= row.keys() for row in rows),
                    502, "invalid_source_response",
                    "The scoring service returned an unexpected result.")
            return {"model_id": entity["id"], "model_version": entity["version"], "rows": [
                {key: result_value(row[key]) for key in entity["score_columns"] if key in row} for row in rows
            ]}
        if action in {"predict", "drift"}:
            operation_name = entity.get("batch_operation", "batch_score") if action == "predict" else entity.get("drift_operation", "drift")
            parameters = {"model_id": entity["id"], "table_ref": args["table_ref"]}
        else:
            operation_name, parameters = args["operation"], args["parameters"]
        operation = config.get("operations", {}).get(operation_name)
        require(operation and grant.roles.intersection(operation["roles"]),
                403, "forbidden", "This operation is outside this identity's access.")
        table_ref = parameters.get("table_ref") or parameters.get("dataset")
        dataset = datasets.get(table_ref)
        if table_ref:
            require(dataset, 403, "forbidden", "Job input is outside this identity's access.")
            audit["dataset_ids"] = [dataset["dataset_id"]]
        model = models.get(parameters.get("model_id"))
        if operation["kind"] == "writeback":
            dataset = datasets.get("curated.order_reviews")
            require(dataset, 403, "forbidden", "The write target is outside this identity's access.")
            audit["dataset_ids"] = [dataset["dataset_id"]]
        if operation["target"] in {"train", "retrain"}:
            dataset = datasets.get("curated.model_training")
            if dataset:
                audit["dataset_ids"] = [dataset["dataset_id"]]
        runtime = self._runtime_parameters(operation, parameters, dataset, model, grant)
        estimate = {"cost_usd": operation["cost_usd"], "seconds": operation["seconds"]}
        require(0 <= estimate["cost_usd"] <= config.get("budget_per_action_usd", 10),
                422, "budget_exceeded", "Estimated cost exceeds the workspace action limit.")
        claim, fresh = self._authorize(
            workspace, principal, name, args, correlation, request_key, approval_id, estimate,
            [operation_name, operation, runtime, dataset, model, sorted(grant.roles), grant.row_scopes],
            "job")
        audit.update(approval_id=claim["id"], operation=operation_name, job_id=claim["id"])
        payload = claim["data"]
        operation = {**operation, "_name": operation_name}
        if not fresh:
            saved_job = payload.get("job")
            retryable = operation["kind"] in {"function", "writeback", "pipeline_author", "notebook"}
            retryable = retryable and (not saved_job or saved_job["status"] in {"submitting", "submission_unknown"})
            if retryable and now() - claim["updated_at"] >= 45:
                with self.store.transaction(workspace) as conn:
                    latest = self.store.claim(conn, workspace, claim["id"])
                    if latest["updated_at"] == claim["updated_at"]:
                        self.store.save_claim(conn, workspace, claim["id"], claim["actor"], claim["fingerprint"],
                                              claim["correlation_id"], claim["status"], payload)
                        fresh = True
            if not fresh and saved_job:
                return payload["job"]
            if not fresh and now() - claim["updated_at"] < 45:
                return {"job_id": claim["id"], "status": "submitting", "approval_id": claim["id"]}
            if not fresh:
                return self.job_status(workspace, principal, claim["id"], correlation)
        with self.store.transaction(workspace) as conn:
            previous = self.store.record(conn, workspace, "jobs", claim["id"])
            if not previous:
                self.store.put(conn, workspace, "jobs", claim["id"], principal.actor, claim["correlation_id"],
                           {"job_id": claim["id"], "status": "submitting", "approval_id": claim["id"],
                            "operation": operation_name, "dataset_ids": audit.get("dataset_ids", []),
                            "model_id": model and model["id"], "source_run_id": None,
                            "execution_scope": grant.row_scopes})
        try:
            response = self.adapter.submit(workspace, operation, runtime, claim["id"], claim["correlation_id"], principal.actor)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            definitive = 400 <= status < 500 and status not in (408, 425, 429)
            response = {"status": "failed" if definitive else "submission_unknown", "source_run_id": None,
                        "failure_code": "source_rejected" if definitive else "source_unavailable"}
        except Exception:
            response = {"status": "submission_unknown", "source_run_id": None}
        if "result" in response:
            response["result"] = public_job_result(response["result"])
        job = self._save_job(workspace, claim["id"], response)
        audit["source_run_id"] = job["source_run_id"]
        return job

    @staticmethod
    def _runtime_parameters(operation, params, dataset, model, grant):
        if operation["kind"] == "writeback":
            requested = params["region"]
            require(not grant.row_scopes or grant.row_scopes.get("region") == requested,
                    403, "row_scope", "The write target is outside the caller's row scope.")
            return {**params, "dataset": "curated.order_reviews"}
        if operation["kind"] == "pipeline_author":
            require(not grant.row_scopes, 403, "row_scope", "Pipeline authoring requires workspace-wide access.")
            return params
        if operation["kind"] != "function":
            require(not grant.row_scopes, 403, "row_scope",
                    "This operation has no supported regional execution scope.")
            return params
        target = operation["target"]
        if target in {"train", "retrain"}:
            require(dataset and not grant.row_scopes, 403, "row_scope", "Training requires workspace-wide access.")
            return {"dataset": dataset["id"]}
        if target in {"batch_score", "rescore", "drift"}:
            require(model and dataset, 422, "invalid_arguments", "A readable dataset and model are required.")
            require(not grant.row_scopes or "region" in grant.row_scopes, 403, "row_scope",
                    "This job requires a supported regional grant.")
            return {"dataset": dataset["id"], "model_version": model["version"],
                    "regions": [grant.row_scopes.get("region", "*")]}
        require(not grant.row_scopes, 403, "row_scope",
                "This operation has no supported regional execution scope.")
        return params

    @staticmethod
    def _with_source_inputs(sources, datasets):
        expanded = dict.fromkeys(dataset["id"] for dataset in sources)
        for dataset in sources:
            expanded.update(dict.fromkeys(dataset.get("source_objects", ())))
        return [datasets[name] for name in expanded]

    @staticmethod
    def _sources(datasets, checked):
        return [{"dataset_id": dataset["dataset_id"], "object_name": dataset["id"],
                 "source_run_id": dataset["lineage"].get("source_run_id"),
                 "freshness": datetime.fromtimestamp(dataset["lineage"]["observed_at"], timezone.utc).isoformat()
                 if dataset["lineage"].get("observed_at") else None,
                 "catalog_checked_at": checked,
                 "modified_at": dataset["modified_at"], "lineage": dataset["lineage"]} for dataset in datasets]

    def _scan_estimate(self, workspace, principal, plan, config):
        """Pre-execution plan check: reject queries whose estimated scan exceeds the workspace ceiling."""
        explain = getattr(self.adapter, "explain", None)
        scan = explain(workspace, principal, plan) if explain else {"rows_scanned": None, "full_scans": [], "plan": []}
        ceiling = config.get("max_scan_rows")
        rows = scan.get("rows_scanned")
        if ceiling is not None and rows is not None and rows > ceiling:
            raise PolicyError(422, "scan_too_large", "The query would scan more rows than this workspace allows.",
                              rows_scanned=rows, max_scan_rows=ceiling, full_scans=scan.get("full_scans", []),
                              hint="Add a filter (for example a date range or region), aggregate, or join on a key column.")
        return {"rows_scanned": rows, "full_scans": scan.get("full_scans", [])}

    @staticmethod
    def _applied_policy(plan, grant, returned: int) -> dict:
        """What access policy shaped this answer, so the caller can see it: row filter, withheld columns, row cap."""
        scope = {column: value for item in plan.datasets
                 if (column := item.get("row_scope_column")) and column in grant.row_scopes
                 for value in [grant.row_scopes[column]]}
        withheld = sorted({f"{item['id']}.{column['name']}" for item in plan.datasets
                           for column in item.get("columns", []) if column.get("pii")})
        return {"row_scope": scope, "withheld_columns": withheld, "row_limit": plan.limit,
                "limit_reached": returned >= plan.limit}

    def _query_cost(self, config, datasets, visible):
        costs = config.get("scan_estimates_usd", {})
        default = config.get("default_scan_estimate_usd", 0 if self.adapter.mode in ("fixture", "database") else None)
        def estimate(dataset):
            value = costs.get(dataset["id"], default)
            require(isinstance(value, (int, float)) and 0 <= value < float("inf"),
                    503, "cost_unavailable", "A configured scan-cost bound is required.")
            return value

        parts = [max(estimate(dataset), sum(estimate(visible[name]) for name in dataset.get("source_objects", [])))
                 for dataset in datasets]
        # A join reserve covers repeated scans. The database enforces its separate workload budget.
        cost = round(sum(parts) * max(1, len(parts)), 6)
        require(cost <= config.get("max_query_cost_usd", 1), 422, "budget_exceeded",
                "Estimated query cost exceeds the workspace limit.")
        return cost

    def _authorize(self, workspace, principal, action, args, correlation, request_key, approval_id,
                   estimate, plan, execution_type):
        signature = digest([principal.actor, workspace, action, args, estimate, plan])
        action_id = approval_id or str(uuid.uuid5(uuid.NAMESPACE_URL, canonical([
            workspace, principal.actor, action, request_key or correlation
        ])))
        needed = None
        with self.store.transaction(workspace) as conn:
            claim = self.store.claim(conn, workspace, action_id)
            if not claim:
                require(not approval_id, 404, "approval_not_found", "Approval unavailable.")
                payload = {"action": action, "estimate": estimate, "expires_at": now() + APPROVAL_TTL,
                           "execution_type": execution_type,
                           "operation": plan[0] if execution_type == "job" else None,
                           "dataset_ids": [] if execution_type != "job" or not plan[3] else [plan[3]["dataset_id"]],
                           "model_id": None if execution_type != "job" or not plan[4] else plan[4]["id"],
                           "execution_scope": principal.access(workspace).row_scopes}
                claim = self.store.save_claim(conn, workspace, action_id, principal.actor, signature,
                                              correlation, "pending", payload)
            require(claim["actor"] == principal.actor, 404, "approval_not_found", "Approval unavailable.")
            require(claim["fingerprint"] == signature, 409, "approval_mismatch",
                    "The actor, arguments, source, cost, or permitted execution changed.")
            payload = claim["data"]
            if claim["status"] == "executed":
                require(approval_id, 409, "execution_consumed", "Use the original approval ID to retrieve this execution.")
                return claim, False
            require(payload["expires_at"] > now(), 409, "approval_expired", "This approval has expired.")
            require(claim["status"] != "declined", 403, "approval_declined", "This approval was declined.")
            if claim["status"] != "approved" or not approval_id:
                needed = {key: payload[key] for key in ("action", "estimate", "expires_at")}
                needed.update(approval_id=action_id, operation=payload.get("operation"),
                              dataset_ids=payload.get("dataset_ids", []), model_id=payload.get("model_id"))
            else:
                claim = self.store.save_claim(conn, workspace, action_id, principal.actor, signature,
                                              claim["correlation_id"], "executed", payload)
                self.store.audit(conn, workspace, principal.actor, correlation, action="approved_execution", approval_id=action_id,
                                 approver=payload["approver"], operation=payload["action"], outcome="started",
                                 dataset_ids=payload.get("dataset_ids", []), model_id=payload.get("model_id"))
        if needed:
            raise PolicyError(409, "approval_required", "This action requires approval.", **needed)
        return claim, True

    def approval(self, workspace, principal, approval_id, correlation, decision=None):
        identifier(approval_id)
        grant = principal.access(workspace)
        if decision:
            require(principal.user and "approver" in grant.roles, 403, "forbidden", "A user approver is required.")
        with self.store.transaction(workspace) as conn:
            claim = self.store.claim(conn, workspace, approval_id)
            require(claim and (claim["actor"] == principal.actor or "approver" in grant.roles),
                    404, "approval_not_found", "Approval unavailable.")
            payload = claim["data"]
            status = claim["status"]
            if decision and not (payload.get("decision") == decision and payload.get("approver") == principal.actor):
                require(status == "pending" and payload["expires_at"] > now(), 409,
                        "approval_conflict", "This approval can no longer be decided.")
                payload.update(approver=principal.actor, decision=decision, decided_at=now())
                self.store.save_claim(conn, workspace, approval_id, claim["actor"], claim["fingerprint"],
                                      claim["correlation_id"], decision, payload)
                self.store.audit(conn, workspace, principal.actor, correlation, action="approval_decision",
                                 approval_id=approval_id, requester=claim["actor"], outcome=decision)
                status = decision
            return self.approval_view(workspace, claim, status)

    @staticmethod
    def approval_view(workspace, claim, status):
        payload = claim["data"]
        return {"approval_id": claim["id"], "workspace_id": workspace, "actor": claim["actor"], "status": status,
                "correlation_id": claim["correlation_id"],
                **{name: payload[name] for name in ("action", "estimate", "expires_at", "approver", "decision",
                                                   "operation", "dataset_ids", "model_id") if name in payload}}

    def approvals(self, workspace, principal, limit):
        grant = principal.access(workspace, *WORKSPACE_ROLES)
        actor = None if "approver" in grant.roles else principal.actor
        current = now()
        return [self.approval_view(workspace, claim, "expired" if claim["status"] == "pending"
                                   and claim["data"]["expires_at"] <= current else claim["status"])
                for claim in self.store.claims(workspace, actor, limit)]

    def _save_job(self, workspace, job_id, response):
        with self.store.transaction(workspace) as conn:
            claim = self.store.claim(conn, workspace, job_id)
            previous = self.store.record(conn, workspace, "jobs", job_id)
            if previous and previous["data"]["status"] in TERMINAL:
                return previous["data"]
            data = {**(previous["data"] if previous else {
                "job_id": job_id, "approval_id": job_id, "operation": claim["data"]["operation"],
                "dataset_ids": claim["data"].get("dataset_ids", []), "model_id": claim["data"].get("model_id"),
                "execution_scope": claim["data"].get("execution_scope", {}),
            }), **response}
            record = self.store.put(conn, workspace, "jobs", job_id, claim["actor"], claim["correlation_id"],
                                    data, previous["version"] if previous else None)
            self.store.save_claim(conn, workspace, job_id, claim["actor"], claim["fingerprint"],
                                  claim["correlation_id"], claim["status"], {**claim["data"], "job": data})
            if not previous or previous["version"] != record["version"]:
                self.store.audit(conn, workspace, claim["actor"], claim["correlation_id"], action="job_status",
                                 job_id=job_id, source_run_id=data["source_run_id"], outcome=data["status"],
                                 approver=claim["data"]["approver"], dataset_ids=data["dataset_ids"],
                                 model_id=data["model_id"])
            return data

    def job_status(self, workspace, principal, job_id, correlation):
        identifier(job_id)
        grant = principal.access(workspace)
        with self.store.engine.connect() as conn:
            claim = self.store.claim(conn, workspace, job_id)
            require(claim and (claim["actor"] == principal.actor or "auditor" in grant.roles)
                    and claim["data"]["execution_type"] == "job" and claim["status"] == "executed",
                    404, "job_not_found", "Job unavailable.")
            job = self.store.record(conn, workspace, "jobs", job_id)
        data = job["data"] if job else {}
        operation_name = claim["data"]["operation"]
        operation = self.config[workspace].get("operations", {}).get(operation_name)
        require(operation and (grant.roles.intersection(operation["roles"]) or "auditor" in grant.roles),
                403, "forbidden", "This job is outside this identity's access.")
        if "auditor" not in grant.roles:
            datasets, models, _, _ = self.catalog.view(workspace, grant)
            require(all(item in {value["dataset_id"] for value in datasets.values()}
                        for item in claim["data"].get("dataset_ids", []))
                    and (not claim["data"].get("model_id") or claim["data"]["model_id"] in models)
                    and claim["data"].get("execution_scope", {}) == grant.row_scopes,
                    403, "forbidden", "The job output is outside this identity's current access.")
        if data.get("status") in TERMINAL or now() - claim["updated_at"] < 45 and data.get("status") == "submitting":
            return data
        response = self.adapter.job(workspace, operation, job_id, data.get("source_run_id"))
        if "result" in response:
            response["result"] = public_job_result(response["result"])
        return self._save_job(workspace, job_id, response)
