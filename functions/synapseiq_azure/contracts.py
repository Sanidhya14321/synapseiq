"""Validate trusted-service requests before touching Azure resources."""
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from uuid import UUID


IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}\Z")
REGIONS = {"North", "South", "East", "West"}
CATALOG_KINDS = {
    "dataset.published": "dataset", "dataset.updated": "dataset", "dataset.removed": "dataset",
    "model.registered": "model", "model.drift": "model", "job.result_published": "job",
}
JOINS_SOURCE_COLUMNS = {
    "region", "category", "segment", "order_date", "order_id", "return_count",
    "returned_flag", "order_amount", "refund_amount", "net_amount",
}
PIPELINE_OPERATIONS = {"ingest_returns": "pl_ingest_returns", "remove_returns": "pl_remove_returns"}
OPERATIONS = {"train", "retrain", "batch_score", "rescore", "drift", "curator_cluster", *PIPELINE_OPERATIONS}


class Invalid(ValueError):
    pass


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


class Forbidden(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def string(value, max_size=256):
    if not isinstance(value, str) or not value or len(value) > max_size or any(ord(ch) < 32 for ch in value):
        raise Invalid("Invalid text value")
    return value


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise Invalid("Invalid object identifier")
    return value


def canonical_uuid(value):
    try:
        if str(UUID(value)) == value:
            return value
    except (AttributeError, TypeError, ValueError):
        pass
    raise Invalid("Expected a canonical UUID")


def fields(body, required, optional=()):
    if not isinstance(body, dict) or not set(required) <= body.keys() or body.keys() - set(required) - set(optional):
        raise Invalid("Unexpected or missing fields")


def identity(body, configured_workspace):
    if body["workspace_id"] != configured_workspace:
        raise Forbidden("Workspace not allowed")
    string(body["actor"])
    string(body["correlation_id"])


def event(workspace, event_type, source_run_id, actor, correlation_id, *, database="", schema="",
          name, **metadata):
    kind = CATALOG_KINDS[event_type]
    path = f"datasets/{database}/{schema}/{name}" if kind == "dataset" else f"{kind}s/{name}"
    identity_fields = [workspace, event_type, source_run_id, path]
    return {
        "event_id": fingerprint(identity_fields),
        "event_type": event_type, "workspace_id": workspace, "source_run_id": source_run_id,
        "actor": actor, "correlation_id": correlation_id, "published_at": now(),
        "asset": {"kind": kind, "name": name, "id": f"{workspace}/{path}",
                  **({"database": database, "schema": schema} if database else {}), **metadata},
    }


def catalog_request(body, workspace, database):
    fields(body, ("workspace_id", "event_type", "source_run_id", "actor", "correlation_id", "schema", "name"))
    identity(body, workspace)
    if body["event_type"] not in {"dataset.published", "dataset.updated", "dataset.removed"}:
        raise Invalid("Pipeline catalog notification must reference a dataset")
    schema = identifier(body["schema"])
    if schema not in {"curated", "copilot_views"}:
        raise Forbidden("Catalog schema not allowed")
    return event(workspace, body["event_type"], string(body["source_run_id"]), body["actor"],
                 body["correlation_id"], database=database, schema=schema, name=identifier(body["name"]))


def job_request(body, workspace):
    fields(body, ("workspace_id", "job_id", "actor", "correlation_id", "operation", "parameters"))
    identity(body, workspace)
    canonical_uuid(body["job_id"])
    operation, params = body["operation"], body["parameters"]
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise Invalid("Operation not registered")
    if operation in PIPELINE_OPERATIONS:
        fields(params, ())
        for value in (body["actor"], body["correlation_id"]):
            if '"' in value or chr(92) in value:
                raise Invalid("Pipeline identifiers cannot contain quotes or backslashes")
    elif operation in {"train", "retrain"}:
        fields(params, ("dataset",))
        if params["dataset"] != "curated.model_training":
            raise Forbidden("Training dataset not allowed")
    elif operation == "curator_cluster":
        fields(params, ("input_id",))
        canonical_uuid(params["input_id"])
    else:
        fields(params, ("dataset", "model_version", "regions"))
        if params["dataset"] not in ("curated.orders", "curated.orders_nov"):
            raise Forbidden("Job dataset not allowed")
        canonical_uuid(params["model_version"])
        regions = params["regions"]
        if not isinstance(regions, list) or not regions or not all(isinstance(x, str) for x in regions):
            raise Invalid("Expected a nonempty list of regions")
        if regions != ["*"] and (set(regions) - REGIONS or len(regions) != len(set(regions))):
            raise Forbidden("Invalid region scope")
    return body


def prediction_request(body, workspace):
    fields(body, ("workspace_id", "actor", "correlation_id", "model_id", "model_version", "rows"))
    identity(body, workspace)
    if body["model_id"] != f"{workspace}/models/return_risk":
        raise Forbidden("Model not registered")
    canonical_uuid(body["model_version"])
    if not isinstance(body["rows"], list) or not 1 <= len(body["rows"]) <= 100:
        raise Invalid("Prediction accepts between one and 100 rows")
    for row in body["rows"]:
        fields(row, ("category", "region", "order_amount"))
        string(row["category"], 64)
        string(row["region"], 64)
        amount = row["order_amount"]
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 <= amount <= 1e9:
            raise Invalid("Invalid order amount")
    return body


def publication_request(body, workspace):
    fields(body, ("workspace_id", "operation_id", "actor", "correlation_id", "action", "name",
                  "expected_revision"), ("target_revision", "definition"))
    identity(body, workspace)
    canonical_uuid(body["operation_id"])
    if not identifier(body["name"]).startswith("v_"):
        raise Invalid("Curator view names start with v_")
    if body["expected_revision"] is not None:
        canonical_uuid(body["expected_revision"])
    if body["action"] in ("publish", "validate"):
        if "target_revision" in body or "definition" not in body:
            raise Invalid("Publication requires a proposed definition")
        render_view(body["definition"])
    elif body["action"] == "rollback":
        if "definition" in body or "target_revision" not in body or not body["expected_revision"]:
            raise Invalid("Rollback requires an existing revision and a rollback target")
        target = body["target_revision"]
        if target is not None:
            canonical_uuid(target)
    else:
        raise Invalid("Publication action not supported")
    return body


def render_view(definition, preview=False):
    fields(definition, ("source", "group_by", "metrics"))
    if definition["source"] != "curated.order_facts":
        raise Forbidden("Source has not been reviewed for governed publication")
    groups, metrics = definition["group_by"], definition["metrics"]
    if not isinstance(groups, list) or not isinstance(metrics, dict) or not 1 <= len(metrics) <= 10:
        raise Invalid("Invalid view dimensions or metrics")
    if len(groups) > 5 or any(identifier(x) not in JOINS_SOURCE_COLUMNS for x in groups) or len(groups) != len(set(groups)):
        raise Invalid("Unsupported view dimensions")
    projections = [f"[{column}]" for column in groups]
    for alias, agg in metrics.items():
        if identifier(alias) in groups or not isinstance(agg, list) or len(agg) != 2:
            raise Invalid("Invalid metric definition")
        op, column = agg
        if op not in ("sum", "count", "avg", "min", "max") or identifier(column) not in JOINS_SOURCE_COLUMNS:
            raise Invalid("Unsupported metric")
        if op in ("sum", "avg") and column not in {
            "return_count", "returned_flag", "order_amount", "refund_amount", "net_amount",
        }:
            raise Invalid("Metric requires a numeric column")
        expression = f"[{column}]"
        if op == "avg":
            expression = f"CAST({expression} AS float)"
        projections.append(f"{op.upper()}({expression}) AS [{alias}]")
    group_by = " GROUP BY " + ", ".join(f"[{c}]" for c in groups) if groups else ""
    top = " TOP (5)" if preview else ""
    return f"SELECT{top} {', '.join(projections)} FROM [curated].[order_facts]{group_by}"


def predict(model, rows):
    output = []
    for row in rows:
        amount_z = (row["order_amount"] - model["amount_mean"]) / model["amount_scale"]
        score = (model["intercept"] + model["amount_coef"] * amount_z
                 + model["category_coefs"].get(row["category"], 0)
                 + model["region_coefs"].get(row["region"], 0))
        output.append({"return_probability": 1 / (1 + math.exp(-max(-700, min(700, score))))})
    return output
