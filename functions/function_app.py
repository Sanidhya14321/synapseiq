"""Authenticated Function routes and Azure Storage/Event Grid listeners."""
import json
import logging
import math
from functools import lru_cache, wraps
from uuid import NAMESPACE_URL, uuid5

import azure.functions as func

from synapseiq_azure.actions import author_pipeline, writeback
from synapseiq_azure.clients import Azure, required, same_request
from synapseiq_azure.contracts import (
    Conflict, Forbidden, Invalid, Missing, canonical_uuid, event, fields, fingerprint, identity, string,
)
from synapseiq_azure.service import Service

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
LOG = logging.getLogger("synapseiq.azure")


@lru_cache
def current():
    azure = Azure()
    return azure, Service(azure)


def reply(value, code=200):
    return func.HttpResponse(json.dumps(value, allow_nan=False), status_code=code, mimetype="application/json")


def endpoint(purpose):
    def configure(handler):
        @wraps(handler)
        def wrapped(req):
            try:
                if len(req.get_body()) > 15_000_000:
                    return reply({"error": "Request body too large"}, 413)
                azure, service = current()
                azure.auth(req.headers, purpose)
                return handler(req, azure, service)
            except (Invalid, json.JSONDecodeError) as exc:
                return reply({"error": str(exc)}, 400)
            except Forbidden as exc:
                return reply({"error": str(exc)}, 403)
            except Missing:
                return reply({"error": "Record not found"}, 404)
            except Conflict as exc:
                return reply({"error": str(exc)}, 409)
            except Exception as exc:
                LOG.error("azure_function_failed endpoint=%s error_type=%s", handler.__name__, type(exc).__name__)
                return reply({"error": "Azure operation unavailable"}, 503)
        return wrapped
    return configure


@app.route(route="health", methods=["GET"])
def health(req):
    return reply({"service": "synapseiq-azure"})


@app.route(route="dataset", methods=["POST"])
@endpoint("PIPELINE")
def dataset(req, azure, service):
    return reply(service.incremental(req.get_json(), publish=True))


@app.route(route="catalog_notifier", methods=["POST"])
@endpoint("PIPELINE")
def catalog_notifier(req, azure, service):
    return reply(service.incremental(req.get_json()), 202)


@app.route(route="jobs", methods=["POST"])
@endpoint("CATALOG")
def submit_job(req, azure, service):
    body = req.get_json()
    if isinstance(body, dict) and body.get("operation") == "curator_cluster":
        raise Forbidden("Use the Curator API with the Curator identity")
    return reply(service.submit_job(body), 202)


@app.route(route="jobs/{job_id}", methods=["GET"])
@endpoint("CATALOG")
def get_job(req, azure, service):
    result = service.job_status(req.route_params["job_id"])
    return reply(result)


@app.route(route="job_complete", methods=["POST"])
@endpoint("PIPELINE")
def job_complete(req, azure, service):
    body = req.get_json()
    fields(body, ("job_id", "source_run_id"))
    service.complete_job(body["job_id"], body["source_run_id"])
    return reply({"state": "published"})


@app.route(route="predict", methods=["POST"])
@endpoint("CATALOG")
def predictions(req, azure, service):
    return reply(service.predict(req.get_json()))


@app.route(route="models", methods=["GET"])
@endpoint("CATALOG")
def models(req, azure, service):
    return reply(service.models())


@app.route(route="publications", methods=["POST"])
@endpoint("CURATOR")
def publications(req, azure, service):
    return reply(service.publication(req.get_json()))


@app.route(route="scheduled_drift", methods=["POST"])
@endpoint("PIPELINE")
def scheduled_drift(req, azure, service):
    body = req.get_json()
    fields(body, ("workspace_id", "actor", "correlation_id", "source_run_id", "model_version"))
    identity(body, azure.workspace)
    run = string(body["source_run_id"])
    schedule_path = f"drift_schedules/{fingerprint([azure.workspace, run])}"
    scheduled = azure.read(schedule_path)
    if scheduled:
        same_request(scheduled, body)
        version = scheduled["version"]
    elif body["model_version"]:
        version = canonical_uuid(body["model_version"])
    else:
        models = service.models()["models"]
        if not models:
            return reply({"state": "no_registered_model"})
        version = models[-1]["model_version"]
    azure.create(schedule_path, {"request_hash": fingerprint(body), "version": version})
    scheduled = azure.read(schedule_path)
    same_request(scheduled, body)
    version = scheduled["version"]
    metadata = {key: body[key] for key in ("workspace_id", "actor", "correlation_id")}
    return reply(service.submit_job({
        **metadata, "job_id": str(uuid5(NAMESPACE_URL, f"{azure.workspace}/scheduled_drift/{string(body['source_run_id'])}")),
        "operation": "drift",
        "parameters": {"dataset": "curated.orders_nov", "model_version": version, "regions": ["*"]},
    }), 202)


@app.route(route="curator_clusters", methods=["POST"])
@endpoint("CURATOR")
def cluster(req, azure, service):
    body = req.get_json()
    fields(body, ("workspace_id", "actor", "correlation_id", "job_id", "items"))
    identity(body, azure.workspace)
    job_id = canonical_uuid(body["job_id"])
    items = body["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 500:
        raise Invalid("Expected one to 500 observations")
    dimension = set()
    identifiers = set()
    for item in items:
        fields(item, ("id", "embedding"))
        identifiers.add(string(item["id"], 128))
        vector = item["embedding"]
        if (not isinstance(vector, list) or not 1 <= len(vector) <= 3072
                or any(type(value) not in (float, int) or not -1e6 <= value <= 1e6 for value in vector)
                or not math.hypot(*vector)):
            raise Invalid("Invalid embedding")
        dimension.add(len(vector))
    if len(identifiers) != len(items) or len(dimension) != 1:
        raise Invalid("Signal IDs must be unique and embeddings must have matching dimensions")
    path = f"curator_inputs/{job_id}"
    azure.create_work(path, {"items": items, "request_hash": fingerprint(body)})
    same_request(azure.read_work(path), body)
    request = {key: body[key] for key in ("workspace_id", "actor", "correlation_id", "job_id")}
    return reply(service.submit_job({**request, "operation": "curator_cluster", "parameters": {"input_id": job_id}}), 202)


@app.route(route="curator_clusters/{job_id}", methods=["GET"])
@endpoint("CURATOR")
def cluster_status(req, azure, service):
    job_id = canonical_uuid(req.route_params["job_id"])
    row = azure.read(f"requests/{job_id}")
    if not row or row["request"]["operation"] != "curator_cluster":
        raise Missing("Curator job not found")
    return reply(service.job_status(job_id, from_curator=True))


@app.route(route="writeback", methods=["POST"])
@endpoint("CATALOG")
def approved_writeback(req, azure, service):
    result = writeback(azure, req.get_json())
    item = service.enqueue(event(azure.workspace, "dataset.updated", result["source_run_id"],
                                 result["actor"], result["correlation_id"], database=azure.database,
                                 schema="curated", name="order_reviews", lineage=["published/order_reviews"]))
    service.try_deliver(item["event_id"])
    return reply({**result, "event_id": item["event_id"]})


@app.route(route="pipelines", methods=["POST"])
@endpoint("CATALOG")
def approved_pipeline(req, azure, service):
    return reply(author_pipeline(azure, req.get_json()))


@app.queue_trigger(arg_name="message", queue_name="landing-events", connection="AzureWebJobsStorage")
def landing_file(message: func.QueueMessage):
    azure, service = current()
    payload = json.loads(message.get_body())
    records = payload if isinstance(payload, list) else [payload]
    for record in records:
        service.landing(record, required("LAKE_ACCOUNT"), required("LAKE_RESOURCE_ID"))


@app.timer_trigger(schedule="*/15 * * * * *", arg_name="timer", run_on_startup=False, use_monitor=True)
def durable_dispatch(timer: func.TimerRequest):
    _, service = current()
    service.reconcile()
