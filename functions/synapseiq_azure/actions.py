"""Approved, narrowly typed roadmap operations."""
from .clients import require_record, same_request
from .contracts import Conflict, Forbidden, Invalid, REGIONS, canonical_uuid, fields, fingerprint, identity


def writeback(azure, request):
    fields(request, ("operation_id", "workspace_id", "actor", "correlation_id", "dataset", "order_id",
                     "region", "decision"))
    identity(request, azure.workspace)
    operation = canonical_uuid(request["operation_id"])
    if request["dataset"] != "curated.order_reviews":
        raise Forbidden("Write target is not registered")
    order_id = request["order_id"]
    if type(order_id) is not int or not 1 <= order_id < 2**63:
        raise Invalid("Expected a positive integer order ID")
    if request["region"] not in tuple(REGIONS) or request["decision"] not in ("reviewed", "hold", "release"):
        raise Invalid("Invalid region or review decision")
    # Confirm the selected row and region against the immutable retail source, preserving the pre-approved scope.
    if not azure.order_matches(order_id, request["region"]):
        raise Invalid("Order is not in the authorized region")
    key = f"approved_writebacks/{operation}"
    azure.create(key, {"request_hash": fingerprint(request), "request": request, "state": "committed"})
    same_request(require_record(azure.read(key)), request)
    azure.publish_review(operation, order_id, request["region"], request["decision"])
    return {"operation_id": operation, "workspace_id": azure.workspace, "source_run_id": operation,
            "actor": request["actor"], "correlation_id": request["correlation_id"],
            "object": request["dataset"], "state": "published"}


def author_pipeline(azure, request):
    fields(request, ("operation_id", "workspace_id", "actor", "correlation_id", "template",
                     "hour_utc", "minute_utc", "action"))
    identity(request, azure.workspace)
    operation = canonical_uuid(request["operation_id"])
    if request["template"] != "daily_retail_refresh":
        raise Forbidden("Pipeline template is not registered")
    hour, minute = request["hour_utc"], request["minute_utc"]
    if type(hour) is not int or type(minute) is not int or not 0 <= hour < 24 or not 0 <= minute < 60:
        raise Invalid("Expected a valid UTC hour and minute")
    if request["action"] not in ("validate", "publish", "enable"):
        raise Invalid("Unsupported pipeline action")
    plan = {key: request[key] for key in ("workspace_id", "template", "hour_utc", "minute_utc")}
    name = "approved_" + fingerprint(plan)[:32]
    trigger = name + "_schedule"
    pipeline = {"activities": [{
        "name": "RefreshRetail", "type": "ExecutePipeline", "dependsOn": [],
        "typeProperties": {
            "pipeline": {"type": "PipelineReference", "referenceName": "pl_ingest_returns"},
            "waitOnCompletion": True,
        },
    }]}
    schedule = {
        "type": "ScheduleTrigger",
        "pipelines": [{"pipelineReference": {"type": "PipelineReference", "referenceName": name}}],
        "typeProperties": {"recurrence": {"frequency": "Day", "interval": 1, "timeZone": "UTC",
            "startTime": "2026-01-01T00:00:00Z", "schedule": {"hours": [hour], "minutes": [minute]}}},
    }
    # Read back the referenced template before validation or publication.
    azure.pipeline("pipelines/pl_ingest_returns", author=True)
    outcome = {"workspace_id": azure.workspace, "operation_id": operation, "source_run_id": operation,
               "actor": request["actor"], "correlation_id": request["correlation_id"],
               "pipeline": name, "trigger": trigger, "state": "validated"}
    if request["action"] == "validate":
        return outcome

    op_path = f"approved_pipeline_operations/{operation}/{request['action']}"
    azure.create(op_path, {"request_hash": fingerprint(request), "request": request})
    same_request(require_record(azure.read(op_path)), request)
    path = f"approved_pipelines/{name}"
    if request["action"] == "publish":
        azure.create(path, {"request_hash": fingerprint(plan), "state": "draft"})
    with azure.lock_before_read(path) as lease:
        current = require_record(azure.read(path))
        same_request(current, plan)
        if request["action"] == "publish" and current["state"] == "draft":
            for kind, identifier, body in (("pipelines", name, pipeline), ("triggers", trigger, schedule)):
                azure.pipeline(f"{kind}/{identifier}", "PUT", author=True, json={"properties": body})
                azure.pipeline(f"{kind}/{identifier}", author=True)
            current["state"] = "published"
        if request["action"] == "enable" and current["state"] != "enabled":
            if current["state"] != "published":
                raise Conflict("Publish the approved pipeline before enabling its schedule")
            status = azure.pipeline(f"triggers/{trigger}", author=True)
            if status["properties"].get("runtimeState") != "Started":
                azure.pipeline(f"triggers/{trigger}/start", "POST", author=True)
            current["state"] = "enabled"
        azure.put(path, current, lease)
    return {**outcome, "state": current["state"]}
