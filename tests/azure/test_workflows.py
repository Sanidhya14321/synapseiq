from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path

import httpx
import jsonschema
import pytest

from function_app import app
from synapse.pipelines.compiler import artifacts
from synapseiq_azure.actions import author_pipeline, writeback
from synapseiq_azure.contracts import Conflict, Forbidden, Invalid, fingerprint, job_request, publication_request
from synapseiq_azure.service import Service

FIXTURES = Path(__file__).resolve().parents[2] / "synapse/fixtures"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


JOB = fixture("job")
PUBLICATION = fixture("publication")
RUN = "dddddddd-1234-4444-8899-dddddddddddd"


class AzureFake:
    workspace = JOB["workspace_id"]
    database = "synapseiq"

    def __init__(self):
        self.data = {}
        self.work = {}
        self.delivery_status = 200
        self.deliveries = []
        self.views = {}
        self.calls = []
        self.fail_launch = False
        self.finish_status = "Succeeded"

    def create(self, path, record):
        if path in self.data:
            return False
        self.data[path] = deepcopy(record)
        return True

    def read(self, path):
        return deepcopy(self.data.get(path))

    def read_work(self, path):
        return deepcopy(self.work.get(path))

    def create_work(self, path, value):
        if path in self.work:
            return False
        self.work[path] = deepcopy(value)
        return True

    def read_artifact(self, path):
        return self.read(path)

    def paths(self, prefix):
        return [path for path in self.data if path.startswith(prefix)]

    def put(self, path, state, lease):
        assert lease == path
        self.data[path] = deepcopy(state)

    @contextmanager
    def lock(self, path):
        assert path in self.data
        yield path

    def lock_before_read(self, path):
        return self.lock(path)

    def deliver(self, event):
        self.deliveries.append(deepcopy(event))
        return self.delivery_status

    def check_view(self, definition):
        assert definition["source"] == "curated.order_facts"

    def set_view(self, name, definition):
        self.views[name] = definition

    def increment(self, name, keep):
        if keep:
            self.views[name] = True
        else:
            self.views.pop(name, None)

    def catalog_exists(self, schema, name):
        return name in self.views

    def copy_landing(self, name, tag, snapshot):
        return tag != "expired"

    def publish_landing(self, name, path):
        self.views[name] = path

    def publish_scores(self, job_id, attempt):
        assert attempt == RUN
        return "return_risk_" + job_id.replace("-", "")

    def pipeline(self, path, method="GET", **kwargs):
        self.calls.append((path, method))
        if path.endswith("createRun"):
            if self.fail_launch:
                raise httpx.ReadTimeout("ambiguous")
            return {"runId": RUN}
        if path == "queryPipelineRuns":
            return {"value": [{"parameters": {"job_id": JOB["job_id"]}, "runId": RUN}]}
        if path.startswith("pipelineruns/"):
            return {"status": self.finish_status}
        return {"properties": {"runtimeState": "Stopped"}}

    def order_matches(self, order, region):
        return order == 105 and region == "South"

    def publish_review(self, operation, order, region, decision):
        self.create(f"reviews/{operation}", {"order": order, "region": region, "decision": decision})


@pytest.fixture
def azure():
    return AzureFake()


def test_contract_examples_and_index():
    schema = fixture("catalog-event.schema")
    for name in ("return_risk", "returns_nov", "vendor_feed"):
        event = fixture(f"event_{name}")
        jsonschema.validate(event, schema, format_checker=jsonschema.FormatChecker())
        path = event["asset"]["id"].removeprefix(event["workspace_id"] + "/")
        assert event["event_id"] == fingerprint([event["workspace_id"], event["event_type"], event["source_run_id"], path])
    job_request(JOB, JOB["workspace_id"])
    publication_request(PUBLICATION, JOB["workspace_id"])
    routes = {binding.route for function in app.get_functions() for binding in function.get_bindings()
              if binding.type == "httpTrigger"}
    assert {"jobs", "catalog_notifier", "publications", "predict", "curator_clusters", "writeback", "pipelines"} <= routes


def test_incremental_outbox_preserves_bytes_and_terminal_errors(azure):
    service = Service(azure)
    body = dict(workspace_id=azure.workspace, actor="synthetic", correlation_id="r01",
                source_run_id=RUN, schema="curated", name="returns_nov", event_type="dataset.published")
    service.incremental(body, publish=True)
    azure.delivery_status = 503
    published = service.incremental(body)
    assert azure.data["outbox/" + published["event_id"]]["status"] == "pending"
    azure.delivery_status = 200
    service.reconcile()
    assert len(azure.deliveries) == 2 and azure.deliveries[0] == azure.deliveries[1]
    service.incremental(body)
    assert len(azure.deliveries) == 2
    azure.delivery_status = 403
    failed = service.incremental({**body, "source_run_id": "demo-second-run"})
    service.reconcile()
    assert len(azure.deliveries) == 3
    assert azure.data["outbox/" + failed["event_id"]]["status"] == "rejected"
    removed = {**body, "event_type": "dataset.removed", "source_run_id": "demo-removal"}
    service.incremental(removed, publish=True)
    service.incremental(removed)
    assert azure.deliveries[-1]["event_type"] == "dataset.removed"


def test_versioned_publish_repeat_and_rollback(azure):
    service = Service(azure)
    assert service.publication({**PUBLICATION, "operation_id": RUN, "action": "validate"}) == {"validated": True}
    result = service.publication(PUBLICATION)
    assert result == service.publication(PUBLICATION)
    assert result["event"]["asset"]["name"] == PUBLICATION["name"]
    jsonschema.validate(result["event"], fixture("catalog-event.schema"))
    assert result["event"]["asset"]["reviewed_view"] == {
        "source": "curated.order_facts", "group_by": ["region"], "metrics": {"net_revenue": "net_amount"},
    }
    changed = deepcopy(PUBLICATION)
    changed["definition"]["group_by"] = ["category"]
    with pytest.raises(Conflict):
        service.publication(changed)
    rollback = {key: value for key, value in PUBLICATION.items() if key != "definition"}
    rollback.update(operation_id="66666666-9999-4444-8899-dddddddddddd", action="rollback",
                    expected_revision=result["revision"], target_revision=None)
    restored = service.publication(rollback)
    assert restored["revision"] is None
    assert "reviewed_view" not in restored["event"]["asset"]
    assert restored == service.publication(rollback)
    assert azure.views[PUBLICATION["name"]] is None
    with pytest.raises(Forbidden):
        service.publication({**changed, "definition": {**changed["definition"], "source": "raw_retail.customers"}})


def test_landing_is_allowlisted_and_late_event_does_not_replace(azure):
    service = Service(azure)
    record = {"topic": "configured", "id": RUN, "eventType": "Microsoft.Storage.BlobCreated",
              "subject": "/blobServices/default/containers/landing/blobs/vendor_feed.parquet",
              "data": {"api": "FlushWithClose", "url": "https://lake.dfs.core.windows.net/landing/vendor_feed.parquet",
                       "eTag": "new"}}
    first = service.landing(record, "lake", "configured")
    assert first == service.landing(record, "lake", "configured")
    stale = {**record, "data": {**record["data"], "eTag": "expired"}}
    assert service.landing(stale, "lake", "configured")["status"] == "superseded_or_oversized"
    with pytest.raises(Invalid):
        service.landing({**record, "topic": "unsolicited"}, "lake", "configured")
    with pytest.raises(Invalid):
        service.landing({**record, "data": {**record["data"], "url": "https://elsewhere.invalid/vendor_feed.parquet"}},
                        "lake", "configured")


def put_result(azure, request, payload):
    azure.create_work(f"jobs/{request['job_id']}/{RUN}/result.json", {
        **payload, **{key: request[key] for key in ("job_id", "workspace_id", "actor", "correlation_id", "operation")},
        "source_run_id": RUN,
    })


def test_ambiguous_launch_reconciles_without_second_submission(azure):
    service = Service(azure)
    azure.fail_launch = True
    azure.create(f"models/{JOB['parameters']['model_version']}", {"registered": True})
    assert service.submit_job(JOB)["state"] == "submitting"
    assert service.submit_job(JOB)["source_run_id"] == RUN
    assert sum(path.endswith("createRun") for path, _ in azure.calls) == 1
    put_result(azure, JOB, {"model_version": JOB["parameters"]["model_version"]})
    result = service.job_status(JOB["job_id"])
    assert result["state"] == "published"
    assert service.job_status(JOB["job_id"]) == result
    assert azure.deliveries[-1]["asset"]["schema"] == "copilot_outputs"
    with pytest.raises(Conflict):
        service.submit_job({**JOB, "actor": "other"})


def test_model_registered_then_inferred_and_drift_notified(azure):
    service = Service(azure)
    training = {**JOB, "operation": "train", "parameters": {"dataset": "curated.model_training"}}
    service.submit_job(training)
    signature = fixture("event_return_risk")["asset"]["signature"]
    model_id = f"{azure.workspace}/models/return_risk"
    asset = {"model_id": model_id, "model_version": JOB["job_id"], "signature": signature,
             "trained_at": "2026-01-01", "model_path": f"artifacts/return_risk/{JOB['job_id']}/{RUN}/portable.json"}
    put_result(azure, training, asset)
    service.complete_job(JOB["job_id"], RUN)
    assert service.models()["models"][0]["model_id"] == asset["model_id"]
    assert azure.deliveries[-1]["event_type"] == "model.registered"
    azure.create(asset["model_path"], {"amount_mean": 0, "amount_scale": 1, "intercept": 0,
                 "amount_coef": 0, "category_coefs": {}, "region_coefs": {}})
    assert service.predict({"workspace_id": azure.workspace, "actor": "synthetic", "correlation_id": "corr",
                            "model_id": model_id, "model_version": JOB["job_id"],
                            "rows": [{"category": "Electronics", "region": "South", "order_amount": 1}]})[
        "predictions"] == [{"return_probability": 0.5}]
    drift = {**JOB, "job_id": "eeeeeeee-1234-4444-8899-dddddddddddd", "operation": "drift",
             "parameters": {**JOB["parameters"], "model_version": JOB["job_id"]}}
    service.submit_job(drift)
    put_result(azure, drift, {"model_version": JOB["job_id"],
                              "drift_detected": True, "psi": {"amount": 0.3}})
    service.complete_job(drift["job_id"], RUN)
    assert azure.deliveries[-1]["event_type"] == "model.drift"


def test_approved_writeback_and_pipeline_are_retry_safe(azure):
    base = {key: PUBLICATION[key] for key in ("operation_id", "workspace_id", "actor", "correlation_id")}
    requested = {**base, "dataset": "curated.order_reviews", "order_id": 105, "region": "South", "decision": "hold"}
    assert writeback(azure, requested) == writeback(azure, requested)
    with pytest.raises(Conflict):
        writeback(azure, {**requested, "decision": "release"})
    with pytest.raises(Invalid):
        writeback(azure, {**requested, "region": "North"})
    plan = {**base, "template": "daily_retail_refresh", "hour_utc": 13, "minute_utc": 0}
    assert author_pipeline(azure, {**plan, "action": "validate"})["state"] == "validated"
    for _ in range(2):
        assert author_pipeline(azure, {**plan, "action": "publish"})["state"] == "published"
    for _ in range(2):
        assert author_pipeline(azure, {**plan, "action": "enable"})["state"] == "enabled"
    assert author_pipeline(azure, {**plan, "action": "publish"})["state"] == "enabled"
    assert sum(method == "PUT" for _, method in azure.calls) == 2


def test_workload_definition_dependencies_and_secure_inputs(azure):
    bundle = artifacts(azure.workspace, "lake", "spark", "https://notifier.invalid", "api://notifier", "private-ir",
                       "https://curator.invalid", "api://curator")
    assert len(bundle["notebooks"]["nb_synapseiq_workload"]["cells"]) == 3
    jobs = bundle["pipelines"]["pl_spark_job"]["activities"]
    assert jobs[1]["dependsOn"][0]["activity"] == jobs[0]["name"]
    assert jobs[1]["typeProperties"]["connectVia"]["referenceName"] == "private-ir"
    dataset = bundle["pipelines"]["pl_ingest_returns"]["activities"]
    assert dataset[1]["dependsOn"][0] == {"activity": "LoadCurated", "dependencyConditions": ["Succeeded"]}
    assert set(bundle["triggers"]) == {"tr_nightly_curator", "tr_daily_digest", "tr_daily_anomaly"}


def test_publication_resumes_after_uncertain_ddl(azure):
    service = Service(azure)
    first = azure.set_view

    def interrupted(name, value):
        first(name, value)
        raise RuntimeError("worker interrupted after SQL applied")

    azure.set_view = interrupted
    with pytest.raises(RuntimeError):
        service.publication(PUBLICATION)
    azure.set_view = first
    with pytest.raises(Conflict):
        service.publication({**PUBLICATION, "operation_id": RUN})
    assert service.publication(PUBLICATION)["revision"] == PUBLICATION["operation_id"]


def test_entra_auth_checks_signature_oid_and_service_claims(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    from synapseiq_azure.clients import Azure

    identity = Azure.__new__(Azure)
    identity.tenant = "00000000-0000-0000-0000-000000000011"
    identity.audiences = ["api://synapseiq-testing"]
    caller = "00000000-0000-0000-0000-000000000012"
    monkeypatch.setenv("CATALOG_CALLER_OIDS", caller)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    different_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    identity.keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key()))
    now = datetime.now(timezone.utc)
    claims = dict(tid=identity.tenant, iss=f"https://login.microsoftonline.com/{identity.tenant}/v2.0",
                  oid=caller, aud=identity.audiences[0], iat=now, exp=now + timedelta(minutes=1))

    def headers(extra=None, signer=key):
        return {"Authorization": "Bearer " + jwt.encode({**claims, **(extra or {})}, signer, algorithm="RS256")}

    identity.auth(headers(), "CATALOG")
    for altered in ({"aud": "wrong"}, {"scp": "access_as_user"}, {"oid": "unknown"},
                    {"tid": "other-tenant"}, {"exp": now - timedelta(minutes=1)}):
        with pytest.raises(Forbidden):
            identity.auth(headers(altered), "CATALOG")
    with pytest.raises(Forbidden):
        identity.auth(headers(signer=different_key), "CATALOG")


def test_rollback_to_existing_revision_restores_reviewed_metadata(azure):
    first = Service(azure).publication(PUBLICATION)
    service = Service(azure)
    edited = {
        **PUBLICATION, "operation_id": RUN, "expected_revision": first["revision"],
        "definition": {"source": "curated.order_facts", "group_by": ["region"],
                       "metrics": {"gross": ["sum", "order_amount"]}},
    }
    second = service.publication(edited)
    request = {key: value for key, value in edited.items() if key != "definition"}
    request.update(operation_id="11111111-9999-4444-8899-dddddddddddd",
                   action="rollback", expected_revision=second["revision"], target_revision=first["revision"])
    rolled_back = service.publication(request)
    assert rolled_back["revision"] == first["revision"]
    assert rolled_back["event"]["asset"]["reviewed_view"] == first["event"]["asset"]["reviewed_view"]
    assert rolled_back["event"]["asset"]["version"] == first["revision"]
