"""Durable publication, catalog delivery and Spark operation orchestration."""
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx

from .clients import require_record, same_request
from .contracts import (
    Conflict, Forbidden, Invalid, PIPELINE_OPERATIONS, canonical_uuid, catalog_request, event, fingerprint,
    identifier, job_request, now, predict, prediction_request, publication_request, string,
)

LOG = logging.getLogger("synapseiq.azure")


class Service:
    def __init__(self, azure):
        self.azure = azure
        self.workspace = azure.workspace
        self.database = azure.database

    def enqueue(self, item):
        path = f"outbox/{item['event_id']}"
        self.azure.create(path, {"event": item, "status": "pending", "attempts": 0})
        return self.azure.read(path)["event"]

    def deliver(self, event_id):
        path = f"outbox/{event_id}"
        with self.azure.lock(path) as lease:
            record = self.azure.read(path)
            if record["status"] != "pending":
                return
            try:
                status = self.azure.deliver(record["event"])
            except (httpx.TransportError, ConnectionError):
                status = 503
            record["attempts"] += 1
            record["last_status"] = status
            if 200 <= status < 300:
                record["status"] = "delivered"
            elif status < 500 and status not in (408, 429):
                record["status"] = "rejected"
            self.azure.put(path, record, lease)
            if record["status"] == "rejected":
                LOG.error("Catalog event %s rejected with HTTP %s", event_id, status)

    def try_deliver(self, event_id):
        try:
            self.deliver(event_id)
        except Exception as exc:
            LOG.warning("Catalog event %s queued (%s)", event_id, type(exc).__name__)

    def incremental(self, body, publish=False):
        item = catalog_request(body, self.workspace, self.database)
        if item["asset"]["name"] != "returns_nov" or body["schema"] != "curated":
            raise Forbidden("Pipeline asset is not configured")
        keep = body["event_type"] != "dataset.removed"
        if publish:
            self.azure.increment(item["asset"]["name"], keep)
            return {"published": keep}
        if self.azure.catalog_exists("curated", "returns_nov") != keep:
            raise Conflict("The notified dataset has not reached the requested state")
        item["asset"]["lineage"] = ["curated.orders_nov", "curated.returns"] if keep else []
        item = self.enqueue(item)
        self.try_deliver(item["event_id"])
        return {"event_id": item["event_id"]}

    def landing(self, notification, account, account_id):
        subject = notification.get("subject", "")
        prefix = "/blobServices/default/containers/landing/blobs/"
        data = notification.get("data", {})
        suffix = ".parquet"
        if (notification.get("eventType") != "Microsoft.Storage.BlobCreated"
                or not subject.startswith(prefix) or not subject.endswith(suffix)
                or str(notification.get("topic", "")).lower() != account_id.lower()
                or data.get("api") not in {"PutBlob", "PutBlockList", "FlushWithClose"}):
            raise Invalid("Event does not match the configured landing source")
        name = identifier(subject[len(prefix):-len(suffix)])
        if not name.startswith("vendor_"):
            raise Invalid("Landing datasets must use vendor_ names")
        url = urlsplit(data.get("url", ""))
        if (url.scheme != "https" or url.netloc not in {f"{account}.blob.core.windows.net", f"{account}.dfs.core.windows.net"}
                or url.path != f"/landing/{name}.parquet" or url.query or url.fragment):
            raise Invalid("Event storage URL does not match the subject")
        run = string(notification.get("id"), 128)
        tag = string(data.get("eTag"), 128)
        revision = fingerprint([name, tag])
        path = f"landing_state/{name}"
        self.azure.create(path, {"revision": None, "event": None})
        with self.azure.lock(path) as lease:
            state = self.azure.read(path)
            if state["event"]:
                self.enqueue(state["event"])
            if state["revision"] == revision:
                item = state["event"]
            else:
                snapshot = f"vendor/{name}/{revision}.parquet"
                if not self.azure.copy_landing(name, tag, snapshot):
                    return {"status": "superseded_or_oversized"}
                self.azure.publish_landing(name, snapshot)
                item = event(self.workspace, "dataset.updated" if state["revision"] else "dataset.published",
                             run, "event-grid", run, database=self.database, schema="curated",
                             name=name, version=revision, lineage=[f"retail/{snapshot}"])
                self.azure.put(path, {"revision": revision, "event": item}, lease)
                self.enqueue(item)
        self.try_deliver(item["event_id"])
        return {"event_id": item["event_id"]}

    def publication(self, body):
        request = publication_request(body, self.workspace)
        operation = request["operation_id"]
        name = request["name"]
        path = f"publications/{name}"
        operation_path = f"publication_ids/{operation}"
        self.azure.create(operation_path, {"request_hash": fingerprint(request)})
        same_request(self.azure.read(operation_path), request)
        self.azure.create(path, {"current": None, "history": {}, "last": None, "active": None})
        with self.azure.lock(path) as lease:
            record = self.azure.read(path)
            last = record["last"]
            if last:
                self.enqueue(record["history"][last]["event"])
            if operation in record["history"]:
                revision = record["history"][operation]
            else:
                if record.get("active") not in (None, operation):
                    raise Conflict("An earlier publication is incomplete")
                if request["expected_revision"] != record["current"]:
                    raise Conflict("The published view revision changed")
                if request["action"] == "validate":
                    self.azure.check_view(request["definition"])
                    return {"validated": True}
                if request["action"] == "rollback":
                    target = request["target_revision"]
                    definition = require_record(record["history"].get(target))["definition"] if target else None
                else:
                    definition = request["definition"]
                    self.azure.check_view(definition)
                record["active"] = operation
                self.azure.put(path, record, lease)
                self.azure.set_view(name, definition)
                effective = (target if request["action"] == "rollback" else operation) if definition else None
                metadata = {}
                if effective:
                    source = definition["source"]
                    metadata = {
                        "version": effective,
                        "lineage": [source],
                        "reviewed_view": {"source": source, "group_by": definition["group_by"],
                                          "metrics": {alias: aggregate[1] for alias, aggregate in definition["metrics"].items()}},
                    }
                item = event(self.workspace,
                             "dataset.removed" if definition is None else
                             "dataset.updated" if record["current"] else "dataset.published",
                             operation, request["actor"], request["correlation_id"], database=self.database,
                             schema="copilot_views", name=name,
                             **metadata)
                revision = {"definition": definition, "event": item, "revision": effective}
                record["history"][operation] = revision
                record["current"] = revision["revision"]
                record["last"] = operation
                record["active"] = None
                self.azure.put(path, record, lease)
            item = self.enqueue(revision["event"])
        self.try_deliver(item["event_id"])
        return {"revision": revision["revision"], "event_id": item["event_id"], "event": item}

    def submit_job(self, body):
        request = job_request(body, self.workspace)
        job_id = request["job_id"]
        path = f"requests/{job_id}"
        if request["operation"] in {"batch_score", "rescore", "drift"}:
            require_record(self.azure.read(f"models/{request['parameters']['model_version']}"))
        self.azure.create(path, {"request_hash": fingerprint(body), "request": request,
                                 "submitted_at": now(), "state": "queued", "run_id": None})
        same_request(self.azure.read(path), body)
        try:
            self.launch_job(job_id)
        except Conflict:
            pass  # A concurrent retry is already processing this job.
        return self.job_status(job_id, reconcile=False)

    def launch_job(self, job_id):
        path = f"requests/{job_id}"
        with self.azure.lock(path) as lease:
            state = self.azure.read(path)
            if state["state"] not in ("queued", "submitting"):
                return
            request = state["request"]
            pipeline = PIPELINE_OPERATIONS.get(request["operation"], "pl_spark_job")
            if state["state"] == "queued":
                ticket = {"request": request}
                if not self.azure.create_work(f"requests/{job_id}", ticket):
                    if self.azure.read_work(f"requests/{job_id}") != ticket:
                        raise Conflict("Spark input receipt does not match the submitted workload")
                state["state"] = "submitting"
                self.azure.put(path, state, lease)
                try:
                    params = {"job_id": job_id}
                    if request["operation"] in PIPELINE_OPERATIONS:
                        params.update(actor=request["actor"], correlation_id=request["correlation_id"])
                    run = self.azure.pipeline(f"pipelines/{pipeline}/createRun", "POST", json=params)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 429:
                        state["state"] = "queued"
                        self.azure.put(path, state, lease)
                    elif 400 <= exc.response.status_code < 500 and exc.response.status_code != 408:
                        state["state"] = "failed"
                        state["failure"] = "Synapse rejected pipeline submission"
                        self.azure.put(path, state, lease)
                    # Unknown outcomes are resolved by queryPipelineRuns. Never blindly issue another POST.
                    return
                except httpx.TransportError:
                    return
                state.update(state="running", run_id=canonical_uuid(run["runId"]))
            else:
                query = {
                    "lastUpdatedAfter": (datetime.fromisoformat(state["submitted_at"]) - timedelta(minutes=1)).isoformat(),
                    "lastUpdatedBefore": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
                    "filters": [{"operand": "PipelineName", "operator": "Equals", "values": [pipeline]}],
                }
                runs = []
                while True:
                    response = self.azure.pipeline("queryPipelineRuns", "POST", json=query)
                    runs.extend(item for item in response["value"] if item.get("parameters", {}).get("job_id") == job_id)
                    if not response.get("continuationToken"):
                        break
                    query["continuationToken"] = response["continuationToken"]
                if runs:
                    state.update(state="running", run_id=canonical_uuid(runs[0]["runId"]))
            self.azure.put(path, state, lease)

    def complete_job(self, job_id, run_id):
        path = f"requests/{canonical_uuid(job_id)}"
        canonical_uuid(run_id)
        with self.azure.lock(path) as lease:
            record = require_record(self.azure.read(path))
            if record.get("run_id") not in (None, run_id):
                raise Conflict("Completion run identifier does not match")
            if record["state"] == "published":
                if record.get("event"):
                    self.enqueue(record["event"])
                return
            result = require_record(self.azure.read_work(f"jobs/{job_id}/{run_id}/result.json"))
            request = record["request"]
            operation = request["operation"]
            if any(result.get(key) != value for key, value in {
                "job_id": job_id, "source_run_id": run_id, "workspace_id": self.workspace,
                "actor": request["actor"], "operation": operation,
                "correlation_id": request["correlation_id"],
            }.items()):
                raise Conflict("Spark receipt does not match the submitted workload")
            args = (self.workspace, run_id, request["actor"], request["correlation_id"])
            published_event = None
            if operation in ("train", "retrain"):
                if (result.get("model_version") != job_id
                        or result.get("model_id") != f"{self.workspace}/models/return_risk"
                        or result.get("model_path") != f"artifacts/return_risk/{job_id}/{run_id}/portable.json"):
                    raise Conflict("Model artifact provenance does not match the training receipt")
                published_event = event(args[0], "model.registered", *args[1:], name="return_risk",
                                        version=job_id, signature=result["signature"], lineage=[request["parameters"]["dataset"]])
                self.azure.create_work(f"models/{job_id}", result)
                self.azure.create(f"models/{job_id}", result)
            elif operation in ("batch_score", "rescore"):
                name = self.azure.publish_scores(job_id, run_id)
                result["object"] = f"copilot_outputs.{name}"
                published_event = event(args[0], "dataset.published", *args[1:], database=self.database,
                                        schema="copilot_outputs", name=name, version=job_id,
                                        lineage=[request["parameters"]["dataset"], result["model_version"]])
            elif operation == "drift" and result["drift_detected"]:
                published_event = event(args[0], "model.drift", *args[1:], name="return_risk",
                                        version=result["model_version"], drift=result["psi"])
            record.update(state="published", run_id=run_id, result=result, event=published_event)
            self.azure.put(path, record, lease)
            if published_event:
                self.enqueue(published_event)
        if published_event:
            self.try_deliver(published_event["event_id"])

    def job_status(self, job_id, reconcile=True, from_curator=False):
        path = f"requests/{canonical_uuid(job_id)}"
        record = require_record(self.azure.read(path))
        if reconcile and (record["request"]["operation"] == "curator_cluster") != from_curator:
            raise Forbidden("Job belongs to a different service boundary")
        if reconcile and record["state"] == "submitting":
            self.launch_job(job_id)
            record = self.azure.read(path)
        status = record["state"]
        if reconcile and status == "running":
            run = self.azure.pipeline(f"pipelineruns/{record['run_id']}")
            status = {"Failed": "failed", "Cancelled": "cancelled", "Succeeded": "publishing"}.get(run["status"], "running")
            if status in ("failed", "cancelled"):
                with self.azure.lock(path) as lease:
                    latest = self.azure.read(path)
                    if latest["state"] == "running":
                        latest.update(state=status, failure="Synapse reported a terminal pipeline state")
                        self.azure.put(path, latest, lease)
                    record = latest
                    status = record["state"]
            if status == "publishing":
                if record["request"]["operation"] in PIPELINE_OPERATIONS:
                    with self.azure.lock(path) as lease:
                        latest = self.azure.read(path)
                        if latest["state"] == "running":
                            latest.update(state="published", result={"object": "curated.returns_nov"})
                            self.azure.put(path, latest, lease)
                else:
                    self.complete_job(job_id, record["run_id"])
                record = self.azure.read(path)
                status = record["state"]
        return {"job_id": job_id, "workspace_id": self.workspace, "state": status,
                "source_run_id": record["run_id"], "actor": record["request"]["actor"],
                "correlation_id": record["request"]["correlation_id"],
                "result": record.get("result"), "failure": record.get("failure")}

    def models(self):
        entries = [self.azure.read(path) for path in self.azure.paths("models/")]
        return {"models": sorted(entries, key=lambda item: (item["trained_at"], item["model_version"]))}

    def predict(self, body):
        body = prediction_request(body, self.workspace)
        record = require_record(self.azure.read(f"models/{body['model_version']}"))
        model = self.azure.read_artifact(record["model_path"])
        return {"model_id": body["model_id"], "model_version": body["model_version"],
                "workspace_id": self.workspace, "correlation_id": body["correlation_id"],
                "predictions": predict(model, body["rows"])}

    def reconcile(self):
        for path in self.azure.paths("requests/"):
            record = self.azure.read(path)
            try:
                if record["state"] == "published" and record.get("event"):
                    self.enqueue(record["event"])
                elif record["state"] in ("queued", "submitting", "running"):
                    job_id = path.split("/")[-1]
                    if record["state"] == "queued":
                        self.launch_job(job_id)
                    self.job_status(job_id, from_curator=record["request"]["operation"] == "curator_cluster")
            except Exception as exc:
                LOG.warning("Job reconciliation deferred for %s (%s)", path, type(exc).__name__)
        for prefix in ("publications/", "landing_state/"):
            for path in self.azure.paths(prefix):
                state = self.azure.read(path)
                item = state["event"] if prefix == "landing_state/" else state["history"].get(state["last"], {}).get("event")
                if item:
                    self.enqueue(item)
        for path in self.azure.paths("outbox/"):
            if self.azure.read(path)["status"] == "pending":
                self.try_deliver(path.split("/")[-1])
