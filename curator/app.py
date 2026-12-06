"""Curator service endpoints and workspace authorization checks."""
from __future__ import annotations

import asyncio
import logging
import os
import uuid
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Literal
from urllib.parse import urlencode

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from automation.check import REQUIRED_LIVE
from automation.queue import enqueue, process_workspace
from automation.workflows import run_scheduled
from curator.clients import Clients, RemoteFailure, automation_actor
from curator.service import Curator

Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
Workspace = Annotated[str, Field(min_length=1, max_length=512)]
LOG = logging.getLogger("uvicorn.error").getChild("curator.api")


# Fixture workspaces that submitted background work; the worker polls these besides configured ones.
ACTIVE_WORKSPACES: set[str] = set()


def configured_workspaces():
    return set(value for value in os.getenv("CURATOR_AUTOMATION_WORKSPACES", "").split(",") if value)


async def operate(curator: Curator):
    while True:
        for workspace in configured_workspaces() | ACTIVE_WORKSPACES:
            try:
                await asyncio.to_thread(process_workspace, curator, workspace)
            except (RemoteFailure, httpx.TransportError) as failure:
                LOG.warning("curator queue unavailable workspace=%s failure=%s", workspace, type(failure).__name__)
        await asyncio.sleep(3)



REPORT_SECONDS = int(os.getenv("CURATOR_REPORT_SECONDS", "60"))


def run_due_reports(curator: Curator) -> list[dict]:
    """Ask the backend to run due scheduled reports. The backend executes each as its owner."""
    clients = curator.clients
    correlation = str(uuid.uuid4())
    listing = clients.request("GET", f"{clients.backend}/v1/workspaces", clients.service_token("BACKEND"), correlation)
    results = []
    for entry in listing.get("workspaces", []):
        if "curator" in entry.get("roles", []):
            results.append(clients.backend_request("POST", entry["id"], "subscriptions/run-due", correlation))
    return results


async def schedule_reports(curator: Curator):
    while True:
        await asyncio.sleep(REPORT_SECONDS)
        try:
            for result in await asyncio.to_thread(run_due_reports, curator):
                if result.get("ran"):
                    LOG.info("scheduled reports workspace=%s ran=%s triggered=%s suspended=%s errors=%s",
                             result["workspace_id"], result["ran"], result["triggered"],
                             result["suspended"], result["errors"])
        except (RemoteFailure, httpx.TransportError) as failure:
            LOG.warning("scheduled reports unavailable failure=%s", type(failure).__name__)


class Run(BaseModel):
    workspace_id: Workspace
    run_id: Identifier
    correlation_id: Identifier


class Schedule(Run):
    workflow: Literal["digest", "anomaly"]


class Decision(BaseModel):
    workspace_id: Workspace
    decision_id: Identifier
    action: Literal["approve", "reject", "rollback"]
    correlation_id: Identifier
    # Fixture callers may opt into the queued path; live deployments always queue publications.
    background: bool = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    with httpx.Client(timeout=httpx.Timeout(90, connect=8), trust_env=False) as http:
        app.state.curator = Curator(Clients(http))
        if not app.state.curator.clients.local:
            missing = [name for name in REQUIRED_LIVE if not os.getenv(name)]
            if missing:
                raise RuntimeError("Curator deployment is missing settings: " + ", ".join(missing))
        worker = asyncio.create_task(operate(app.state.curator))
        reports = asyncio.create_task(schedule_reports(app.state.curator)) if REPORT_SECONDS > 0 else None
        try:
            yield
        finally:
            for task in (worker, reports):
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task


app = FastAPI(title="SynapseIQ Curator", version="1", lifespan=lifespan)


@app.exception_handler(RemoteFailure)
async def remote_error(request: Request, error: RemoteFailure):
    LOG.warning("request failed method=%s path=%s status=%s code=%s correlation_id=%s", request.method,
                request.url.path, error.status, error.code, request.headers.get("X-Correlation-ID"))
    return JSONResponse({"error": {"code": error.code}, "correlation_id": request.headers.get(
        "X-Correlation-ID")}, status_code=error.status)


@app.exception_handler(httpx.TransportError)
async def transport_error(request: Request, error: httpx.TransportError):
    return JSONResponse({"error": {"code": "service_unreachable"}, "correlation_id": request.headers.get(
        "X-Correlation-ID")}, status_code=503)


def curator_dependency(request: Request) -> Curator:
    return request.app.state.curator


def bearer(authorization: Annotated[str, Header()] = "") -> str:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Bearer authentication required")
    return token.strip()


Service = Annotated[Curator, Depends(curator_dependency)]
Token = Annotated[str, Depends(bearer)]


def authorized(curator: Curator, workspace: str, token: str, correlation: str,
               roles: set[str] | None = None, allow_schedule: bool = False,
               human: bool = False) -> str:
    if allow_schedule and (principal := automation_actor(token, workspace)):
        return principal
    access = curator.clients.access(workspace, token, correlation)
    if (roles and not roles.intersection(access.get("roles", []))) or (human and access.get("user") is not True):
        raise RemoteFailure(403, "curator_permission_denied")
    return access["actor"]


@app.get("/health")
def health():
    return {"status": "ok", "profile": os.getenv("SYNAPSEIQ_PROFILE", os.getenv("SYNAPSEIQ_MODE", "fixture"))}


@app.post("/v1/runs")
def run(body: Run, curator: Service, token: Token):
    actor = authorized(curator, body.workspace_id, token, body.correlation_id,
                       {"curator", "reviewer", "approver"}, allow_schedule=True)
    if curator.clients.local:
        return curator.run(body.workspace_id, body.run_id, actor, body.correlation_id)
    return accept(curator, body.workspace_id, "run", body.run_id, actor, body.correlation_id, run_id=body.run_id)


def accept(curator, workspace, kind, identity, actor, correlation, **details):
    local = curator.clients.local
    if workspace not in configured_workspaces() and not local:
        raise RemoteFailure(409, "curator_workspace_not_configured")
    operation_url = os.getenv("CURATOR_URL", "").rstrip("/")
    if not operation_url.startswith("https://"):
        if not local:
            raise RemoteFailure(503, "curator_operation_url_required")
        operation_url = ""
    if local:
        ACTIVE_WORKSPACES.add(workspace)
    record = enqueue(curator, workspace, kind, identity, actor, correlation, **details)
    location = operation_url + "/v1/operations/" + record["id"] + "?" + urlencode({"workspace_id": workspace})
    if record["data"]["status"] == "completed":
        return record["data"]["result"]
    if record["data"]["status"] == "failed":
        failure = record["data"]["error"]
        raise RemoteFailure(failure["status"], failure["code"])
    return JSONResponse({"operation_id": record["id"], "status": "queued",
                         "data": {"status": "queued", "operation_id": record["id"]}},
                        status_code=202, headers={"Location": location, "Retry-After": "5"})


@app.get("/v1/operations/{operation_id}")
def operation(operation_id: Identifier, workspace_id: Workspace, curator: Service, token: Token):
    authorized(curator, workspace_id, token, operation_id,
               {"curator", "reviewer", "approver"}, allow_schedule=True)
    record = curator.clients.get(workspace_id, "automations", operation_id, operation_id)
    if not record or "submission" not in record["data"]:
        raise RemoteFailure(404, "operation_not_found")
    data = record["data"]
    if data["status"] == "failed":
        raise RemoteFailure(data["error"]["status"], data["error"]["code"])
    if data["status"] == "completed":
        return data["result"]
    body = {"operation_id": operation_id, "status": "queued", "attempts": data.get("attempts", 0)}
    submission = data["submission"]
    if submission.get("kind") == "decision":
        # Report the proposal's current lifecycle step so reviewers can follow a long publication.
        proposal = curator.clients.get(workspace_id, "proposals", submission["proposal_id"], operation_id)
        if proposal:
            body["progress"] = proposal["data"].get("status")
    if data.get("error"):
        body["retrying"] = data["error"].get("code")
    return JSONResponse(body, status_code=202, headers={"Retry-After": "5"})


@app.post("/v1/schedule")
def schedule(body: Schedule, curator: Service, token: Token):
    actor = authorized(curator, body.workspace_id, token, body.correlation_id,
                       {"curator", "reviewer", "approver"}, allow_schedule=True)
    return run_scheduled(curator, body.workspace_id, body.run_id, body.workflow, actor, body.correlation_id)


@app.get("/v1/packs/{name}")
def download_pack(name: str, workspace_id: Workspace, curator: Service, token: Token):
    authorized(curator, workspace_id, token, "pack-download")
    return JSONResponse(curator.pack_manifest(name),
                        headers={"Content-Disposition": f'attachment; filename="{name}.json"'})


class ExampleSuggestion(Run):
    question: Annotated[str, Field(min_length=3, max_length=500)]
    sql: Annotated[str, Field(min_length=8, max_length=4000)]


@app.post("/v1/examples")
def suggest_example(body: ExampleSuggestion, curator: Service, token: Token):
    """Propose a question and its SQL as a verified query; a reviewer must approve it before use."""
    actor = authorized(curator, body.workspace_id, token, body.correlation_id,
                       {"reader", "curator", "reviewer", "approver"}, human=True)
    return curator.suggest_example(body.workspace_id, body.run_id, actor, body.correlation_id,
                                   body.question, body.sql)


@app.post("/v1/packs/{name}/proposals")
def pack(name: str, body: Run, curator: Service, token: Token):
    actor = authorized(curator, body.workspace_id, token, body.correlation_id, {"curator", "reviewer", "approver"})
    return curator.pack(body.workspace_id, name, body.run_id, actor, body.correlation_id)


@app.post("/v1/proposals/{proposal_id}/decisions")
def decide(proposal_id: Identifier, body: Decision, curator: Service, token: Token):
    actor = authorized(curator, body.workspace_id, token, body.correlation_id, {"reviewer", "approver"}, human=True)
    if body.action == "reject" or (curator.clients.local and not body.background):
        return curator.decide(body.workspace_id, proposal_id, body.decision_id, body.action, actor, body.correlation_id)
    return accept(curator, body.workspace_id, "decision", f"{proposal_id}:{body.decision_id}", actor,
                  body.correlation_id, proposal_id=proposal_id, decision_id=body.decision_id, action=body.action)


class Rehearse(BaseModel):
    workspace_id: Workspace
    attempt_id: Identifier
    correlation_id: Identifier


@app.post("/v1/proposals/{proposal_id}/rehearsals")
def rehearse(proposal_id: Identifier, body: Rehearse, curator: Service, token: Token):
    actor = authorized(curator, body.workspace_id, token, body.correlation_id, {"reviewer", "approver"}, human=True)
    return curator.rehearse(body.workspace_id, proposal_id, body.attempt_id, actor, body.correlation_id)


@app.get("/v1/releases/policy")
def releases_policy(workspace_id: Workspace, curator: Service, token: Token):
    correlation = str(uuid.uuid4())
    authorized(curator, workspace_id, token, correlation, {"reviewer", "approver", "auditor"})
    return curator.release_policy(workspace_id, correlation)


@app.get("/v1/proposals")
def proposals(workspace_id: Workspace, curator: Service, token: Token,
              correlation: Annotated[str, Header(alias="X-Correlation-ID")] = "curator-list"):
    authorized(curator, workspace_id, token, correlation, {"curator", "reviewer", "approver"})
    return {"records": curator.clients.records(workspace_id, "proposals", correlation, limit=100)}


@app.get("/v1/evaluations")
def evaluations(workspace_id: Workspace, curator: Service, token: Token,
                correlation: Annotated[str, Header(alias="X-Correlation-ID")] = "curator-evaluations"):
    authorized(curator, workspace_id, token, correlation, {"curator", "reviewer", "approver"})
    return {"records": curator.clients.records(workspace_id, "evaluations", correlation, limit=100)}


@app.get("/v1/activity")
def activity(workspace_id: Workspace, curator: Service, token: Token,
             correlation: Annotated[str, Header(alias="X-Correlation-ID")] = "curator-activity"):
    authorized(curator, workspace_id, token, correlation)
    return {"records": curator.clients.records(workspace_id, "activity", correlation, limit=100)}
