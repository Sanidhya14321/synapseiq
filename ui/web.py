"""Same-origin web workspace using the existing governed service interfaces."""
import asyncio
import re
import json
from pathlib import Path
from urllib.parse import quote
from typing import Annotated, Literal
from uuid import uuid4

from chainlit.auth.cookie import get_token_from_cookies
from chainlit.auth.jwt import decode_jwt
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from jwt import InvalidTokenError
from pydantic import BaseModel, ConfigDict, Field
from starlette.staticfiles import StaticFiles

from agent.api import Approval, Ask, Body, Feedback, Id, ProposalDecision, Run, Text, report
from agent.contracts import Actor, ServiceError as IdentityError
from agent.gateway import ServiceError, headers
from agent.dataset_planner import llm_spec, prep_options, rules_spec, tidy_name
from fastapi.responses import PlainTextResponse, StreamingResponse
from integrations.routes import ServiceNowDecision
from ui.auth import actor_from_user, fixture_mode, local_mode

WEB = Path(__file__).with_suffix("")
router = APIRouter(prefix="/workspace/api")


async def user(request: Request):
    if request.method not in {"GET", "HEAD"} and request.headers.get("X-SynapseIQ-UI") != "1":
        raise ServiceError(403, "invalid_origin", "Use the SynapseIQ workspace to submit this action.")
    token = get_token_from_cookies(request.cookies)
    try:
        if token:
            return actor_from_user(decode_jwt(token))
    except (InvalidTokenError, IdentityError, TypeError, KeyError):
        pass
    raise ServiceError(401, "sign_in_required", "Sign in to SynapseIQ to continue.")


User = Annotated[Actor, Depends(user)]


async def scoped(workspace, request, user):
    experience = request.app.state.experience
    return experience, await experience.gateway.actor(user.token, workspace)


class Compare(Body):
    workspaces: Annotated[list[Text], Field(min_length=2, max_length=4)]
    thread_id: Id
    request_id: Id
    question: Text


class QueueDecision(Body):
    decision: Literal["approved", "declined"]


class Schedule(Run):
    workflow: Literal["digest", "anomaly"]


class Signup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Annotated[str, Field(min_length=6, max_length=254)]
    password: Annotated[str, Field(min_length=1, max_length=200)]
    name: Annotated[str, Field(max_length=80)] = ""


RESULTS = Path(__file__).resolve().parents[1] / "eval/results"


def _result_file(name: str) -> dict | None:
    try:
        return json.loads((RESULTS / name).read_text())
    except (OSError, ValueError):
        return None


def _summary(name: str) -> dict | None:
    try:
        data = json.loads((RESULTS / name).read_text())
    except (OSError, ValueError):
        return None
    if "summary" in data:  # one tool vs many
        return {"model": data.get("model"), "summary": data["summary"]}
    failures: dict[str, int] = {}
    for case in data.get("cases", []):
        if not case.get("correct"):
            failures[case.get("failure_category") or case.get("status") or "other"] = \
                failures.get(case.get("failure_category") or case.get("status") or "other", 0) + 1
    auth, approvals = data.get("authorization") or {}, data.get("approvals") or {}
    return {"correct": data.get("correct"), "total": data.get("total"), "accuracy": data.get("accuracy"),
            "median_latency_ms": data.get("median_latency_ms"), "measured_at": data.get("measured_at"),
            "planner": data.get("planner"), "plan_sources": data.get("plan_sources"),
            "by_mode": {mode: {"correct": v.get("correct"), "total": v.get("total"),
                               "by_tier": {t: [x.get("correct"), x.get("total")] for t, x in v.get("by_tier", {}).items()}}
                        for mode, v in (data.get("by_mode") or {}).items()},
            "failures": failures, "attacks": [auth.get("blocked"), auth.get("total")] if auth else None,
            "approvals": [approvals.get("covered"), approvals.get("total")] if approvals else None}


@router.get("/evaluations/summary")
async def evaluation_summary(user: User):
    """Measured results committed under eval/results: golden set per planner, red team, one tool vs many, release."""
    try:
        receipt = json.loads((RESULTS / "release-2026-12-06/receipt.json").read_text())
        release = {"passed": receipt.get("passed"), "steps": len(receipt.get("steps", [])),
                   "generated_at": receipt.get("generated_at")}
    except (OSError, ValueError):
        release = None
    return {"golden": {"deterministic": _summary("golden_deterministic.json"), "llm_chain": _summary("golden_llm_chain.json"),
                       "llm_only": _summary("golden_llm_only.json")},
            "one_vs_many": _summary("one_vs_many.json"), "one_vs_many_scripted": _summary("one_vs_many_scripted.json"), "real_world": _result_file("real_world_chinook.json"),
            "release": release}


@router.get("/config")
async def config(request: Request):
    data = {"fixture": fixture_mode(), "accounts": local_mode()}
    if local_mode():
        gateway = request.app.state.experience.gateway
        data["signup"] = await gateway.request("GET", f"{gateway.backend_url}/v1/accounts/config", "")
    return data


@router.post("/signup")
async def signup(body: Signup, request: Request):
    """Public: create a self-serve account (the browser then signs in through the normal login)."""
    if request.headers.get("X-SynapseIQ-UI") != "1":
        raise ServiceError(403, "invalid_origin", "Use the SynapseIQ workspace to sign up.")
    if not local_mode():
        raise ServiceError(404, "signup_disabled", "Sign-up is not enabled on this deployment.")
    gateway = request.app.state.experience.gateway
    made = await gateway.request("POST", f"{gateway.backend_url}/v1/accounts/signup", "", json=body.model_dump())
    return {"email": made["email"], "workspaces": made["workspaces"]}


@router.get("/session")
async def session(request: Request, user: User):
    data = await request.app.state.experience.gateway.workspaces(user.token)
    name = None
    if local_mode():
        try:
            name = decode_jwt(get_token_from_cookies(request.cookies)).display_name
        except (InvalidTokenError, TypeError):
            pass
    return {**data, "fixture": fixture_mode(), "name": name, "integrations": {
        "teams": request.app.state.teams is not None,
        "servicenow": hasattr(request.app.state, "servicenow_decision"),
        "powerbi": any(getattr(route, "path", None) == "/api/channels/powerbi/{publication_id}"
                       for route in request.app.routes),
    }}


@router.post("/compare")
async def compare(body: Compare, request: Request, user: User):
    gateway = request.app.state.experience.gateway
    actors = await asyncio.gather(*(gateway.actor(user.token, item) for item in body.workspaces))
    if len({actor.workspace_id for actor in actors}) != len(actors):
        raise ServiceError(422, "workspace_required", "Choose distinct workspaces.")
    correlation = str(uuid4())
    return {"turns": await asyncio.gather(*(request.app.state.experience.ask(
        actor, body.thread_id, body.question, body.request_id, mode="federated", correlation_id=correlation,
    ) for actor in actors))}


@router.get("/{workspace}/catalog")
async def catalog(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    tools = await experience.gateway.discover(actor, str(uuid4()))
    return {"tools": tools}


@router.get("/{workspace}/glossary")
async def glossary(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.glossary(actor, str(uuid4()))


@router.get("/{workspace}/describe/{tool}")
async def describe(workspace: str, tool: Id, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    if not tool.startswith("describe_"):
        raise ServiceError(404, "tool_unavailable", "The dataset description is unavailable.")
    request_id = str(uuid4())
    return await experience.gateway.execute(actor, tool, {}, request_id, request_id)


@router.post("/{workspace}/ask")
async def ask(workspace: str, body: Ask, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.ask(actor, **body.model_dump())


@router.get("/{workspace}/threads/{thread_id}")
async def history(workspace: str, thread_id: Id, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return {"turns": await experience.timeline(actor, thread_id)}


class ConversationEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    pinned: bool | None = None


@router.get("/{workspace}/conversations")
async def conversations(workspace: str, request: Request, user: User,
                        q: Annotated[str, Query(max_length=100)] = ""):
    experience, actor = await scoped(workspace, request, user)
    return {"conversations": await experience.conversations(actor, q)}


@router.post("/{workspace}/conversations/{thread_id}")
async def edit_conversation(workspace: str, thread_id: Id, body: ConversationEdit, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.update_conversation(actor, thread_id, body.title, body.pinned)


@router.delete("/{workspace}/conversations/{thread_id}")
async def delete_conversation(workspace: str, thread_id: Id, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    await experience.delete_conversation(actor, thread_id)
    return {"deleted": thread_id}


@router.post("/{workspace}/threads/{thread_id}/recover")
async def recover(workspace: str, thread_id: Id, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return {"turn": await experience.recover(actor, thread_id)}


@router.post("/{workspace}/approvals/{approval_id}/conversation")
async def conversation_decision(workspace: str, approval_id: Id, body: Approval, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.decide(actor, body.thread_id, approval_id, body.decision)


@router.get("/{workspace}/approvals")
@router.get("/{workspace}/jobs")
@router.get("/{workspace}/audit")
async def records(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    kind = request.url.path.rsplit("/", 1)[-1]
    path = "approvals" if kind == "approvals" else f"records/{kind}"
    return await experience.gateway.request(
        "GET", experience.gateway.route(actor, path), actor.token, params={"limit": 100},
    )


@router.post("/{workspace}/approvals/{approval_id}")
async def queue_decision(workspace: str, approval_id: Id, body: QueueDecision, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.approval(actor, approval_id, str(uuid4()), body.decision)


@router.post("/{workspace}/feedback")
async def feedback(workspace: str, body: Feedback, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.feedback(actor, **body.model_dump())


class SubscriptionAlert(Body):
    column: Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,128}$")]
    op: Literal["gte", "lte", "gt", "lt"]
    threshold: Annotated[float, Field(ge=-1e12, le=1e12)]


class Subscribe(Body):
    thread_id: Id
    question_id: Id
    frequency: Literal["hourly", "daily", "weekly"]
    alert: SubscriptionAlert | None = None


class TokenCreate(Body):
    name: Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[\w .:/()-]+$")]
    days: Annotated[int, Field(ge=1, le=90)] = 30


REPO = Path(__file__).resolve().parents[1]


def _client_setup(request: Request) -> dict:
    """What an MCP client needs to launch the 2nd Brain Labs Synapse-generated server for this user."""
    import sys
    return {"command": sys.executable, "args": ["-m", "agent.synapse_stdio"], "pythonpath": str(REPO),
            "backend_url": request.app.state.experience.gateway.backend_url}


@router.get("/tokens")
async def list_tokens(request: Request, user: User):
    gateway = request.app.state.experience.gateway
    listed = await gateway.request("GET", f"{gateway.backend_url}/v1/tokens", user.token)
    return {**listed, "client": _client_setup(request)}


@router.post("/tokens")
async def create_token(body: TokenCreate, request: Request, user: User):
    gateway = request.app.state.experience.gateway
    made = await gateway.request("POST", f"{gateway.backend_url}/v1/tokens", user.token, json=body.model_dump())
    return {**made, "client": _client_setup(request)}


@router.delete("/tokens/{token_id}")
async def revoke_token(token_id: str, request: Request, user: User):
    if not re.fullmatch(r"[0-9a-f]{16}", token_id):
        raise ServiceError(422, "invalid_id", "Unknown token.")
    gateway = request.app.state.experience.gateway
    return await gateway.request("DELETE", f"{gateway.backend_url}/v1/tokens/{token_id}", user.token)


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=2, max_length=40)]
    url: Annotated[str, Field(min_length=12, max_length=500)]
    schemas: Annotated[str, Field(max_length=200)] = ""


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Annotated[str, Field(min_length=6, max_length=254)]
    role: Literal["analyst", "owner"] = "analyst"


# Datasets: combine owned databases, CSV in and out, ML preparation (backend/datasets.py) -------------------------
class DatasetPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: Annotated[str, Field(min_length=3, max_length=2000)]


class DatasetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spec: dict


class CsvBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=2, max_length=40)]
    csv: Annotated[str, Field(min_length=3, max_length=25_000_000)]
    key: Annotated[str, Field(max_length=60)] | None = None


class PrepBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table: Annotated[str, Field(min_length=3, max_length=200)]
    target: Annotated[str, Field(max_length=128)] | None = None
    exclude: list[str] = []
    test_share: int = 20


def _backend(request):
    gateway = request.app.state.experience.gateway
    return gateway, gateway.backend_url


@router.get("/datasets")
async def list_datasets(request: Request, user: User):
    gateway, base = _backend(request)
    return await gateway.request("GET", f"{base}/v1/datasets", user.token)


async def _better_keys(gateway, base, token, spec: dict, preview: dict, sources: list[dict]) -> tuple[dict, dict]:
    """A model can pick a valid but weak join key (country_code instead of country_name). For each join that matches
    under 90% of rows, preview the right table's other text columns as the key and keep whichever matches most."""
    import copy
    for index, item in enumerate(spec.get("inputs") or []):
        on = ((item.get("join") or {}).get("on") or [None])[0]
        if not index or not on:
            continue
        note = next((n for n in preview.get("joins") or [] if n["on"].endswith(f"{item['alias']}.{on['right']}")), None)
        if not note or not note["total"] or note["matched"] >= 0.9 * note["total"]:
            continue
        meta = next((x for x in sources if x["workspace"] == item.get("workspace") and x["table"] == item.get("table")), None)
        if not meta:
            continue
        best = (note["matched"], None, None)
        for column in [c["name"] for c in meta["columns"] if c["type"] in {"text", "character varying", "varchar", "character"}]:
            if column == on["right"]:
                continue
            trial = copy.deepcopy(spec)
            t = trial["inputs"][index]
            t["join"]["on"][0]["right"] = column
            agg = t.get("aggregate")
            if agg:
                agg["group_by"] = [column if g == on["right"] else g for g in agg.get("group_by") or []]
            elif t.get("columns"):
                t["columns"] = [column if c == on["right"] else c for c in t["columns"]]
            try:
                tried = await gateway.request("POST", f"{base}/v1/datasets/preview", token, json={"spec": trial})
            except ServiceError:
                continue
            got = next((n["matched"] for n in tried.get("joins") or [] if n["on"].endswith(f"{item['alias']}.{column}")), 0)
            if got > best[0]:
                best = (got, trial, tried)
        if best[1]:
            best[2]["key_switch"] = {"from": on["right"], "to": best[1]["inputs"][index]["join"]["on"][0]["right"],
                                     "before": note["matched"], "after": best[0], "total": note["total"]}
            spec, preview = best[1], best[2]
    return spec, preview


@router.post("/datasets/plan")
async def plan_dataset(body: DatasetPlan, request: Request, user: User):
    """Plain-language request -> validated spec + preview. The model only fills the spec; the backend checks it."""
    gateway, base = _backend(request)
    listed = await gateway.request("GET", f"{base}/v1/datasets", user.token)
    if not listed.get("enabled"):
        raise ServiceError(503, "datasets_disabled", "Datasets aren't enabled on this server (set SYNAPSEIQ_DERIVED_URL).")
    sources = listed.get("sources") or []
    if len({s["workspace"] for s in sources}) < 1:
        raise ServiceError(409, "no_sources", "Connect a database (or upload a CSV) first: datasets are built from data you own.")
    problem, planner = None, "llm"
    for attempt in range(2):
        spec = await llm_spec(body.request, sources, problem)
        if spec is None:
            break
        spec = tidy_name(spec, body.request)
        try:
            preview = await gateway.request("POST", f"{base}/v1/datasets/preview", user.token, json={"spec": spec})
            spec, preview = await _better_keys(gateway, base, user.token, spec, preview, sources)
            return {"spec": spec, "preview": preview, "planner": planner}
        except ServiceError as error:
            if error.status not in (403, 422):
                raise
            problem = error.message
    planner = "rules"
    try:
        spec = rules_spec(body.request, sources)
    except ValueError as exc:
        raise ServiceError(422, "unclear_request", str(exc) + (f" (The model's last attempt failed: {problem})" if problem else ""))
    preview = await gateway.request("POST", f"{base}/v1/datasets/preview", user.token, json={"spec": spec})
    return {"spec": spec, "preview": preview, "planner": planner}


@router.post("/datasets/preview")
async def preview_dataset(body: DatasetBody, request: Request, user: User):
    gateway, base = _backend(request)
    return await gateway.request("POST", f"{base}/v1/datasets/preview", user.token, json=body.model_dump())


@router.post("/datasets")
async def create_dataset(body: DatasetBody, request: Request, user: User):
    gateway, base = _backend(request)
    return await gateway.request("POST", f"{base}/v1/datasets", user.token, json=body.model_dump(), timeout=300)


@router.post("/datasets/csv")
async def import_csv(body: CsvBody, request: Request, user: User):
    gateway, base = _backend(request)
    return await gateway.request("POST", f"{base}/v1/datasets/csv", user.token, json=body.model_dump(), timeout=300)


@router.delete("/datasets/{workspace}")
async def delete_dataset(workspace: str, request: Request, user: User):
    _, actor = await scoped(workspace, request, user)
    gateway, base = _backend(request)
    return await gateway.request("DELETE", f"{base}/v1/datasets/{actor.route_id}", user.token)


@router.get("/{workspace}/prepare")
async def prepare_plan(workspace: str, request: Request, user: User, table: Annotated[str, Query(max_length=200)] = "",
                       ask: Annotated[str, Query(max_length=2000)] = ""):
    """Profile + recipe. `ask` is the user's sentence: target and exclusions are read from it."""
    _, actor = await scoped(workspace, request, user)
    gateway, base = _backend(request)
    if not table:
        listed = await gateway.request("GET", f"{base}/v1/datasets", user.token)
        found = next((d for d in listed.get("datasets", []) if d["route_id"] == actor.route_id), None)
        if not found:
            raise ServiceError(409, "not_a_dataset", "Switch to a dataset you built (or say “combine …” to build one) before preparing it for ML.")
        table = f"{found['schema']}.{found['table']}"
    first = await gateway.request("GET", f"{base}/v1/workspaces/{actor.route_id}/prepare", user.token, params={"table": table})
    options = prep_options(ask, [c["name"] for c in first["profile"]["columns"]]) if ask else {"target": None, "exclude": []}
    if options["target"] or options["exclude"]:
        first = await gateway.request("GET", f"{base}/v1/workspaces/{actor.route_id}/prepare", user.token,
                                      params={"table": table, "target": options["target"] or "", "exclude": ",".join(options["exclude"])})
    return {**first, "options": options}


@router.post("/{workspace}/prepare")
async def prepare_apply(workspace: str, body: PrepBody, request: Request, user: User):
    _, actor = await scoped(workspace, request, user)
    gateway, base = _backend(request)
    return await gateway.request("POST", f"{base}/v1/workspaces/{actor.route_id}/prepare", user.token,
                                 json=body.model_dump(), timeout=300)


async def _raw(request, user, path, params, media):
    gateway, base = _backend(request)
    response = await gateway.client.get(f"{base}{path}", params=params, headers=headers(user.token))
    if not response.is_success:
        error = (response.json() if response.content else {}).get("error", {})
        raise ServiceError(response.status_code, error.get("code", "service_rejected"), error.get("message", "Export failed."))
    return response


@router.get("/{workspace}/csv")
async def export_csv(workspace: str, request: Request, user: User, table: Annotated[str, Query(max_length=200)]):
    _, actor = await scoped(workspace, request, user)
    response = await _raw(request, user, f"/v1/workspaces/{actor.route_id}/csv", {"table": table}, "text/csv")
    return StreamingResponse(iter([response.content]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": response.headers.get("content-disposition", 'attachment; filename="table.csv"')})


@router.get("/{workspace}/recipe")
async def recipe_code(workspace: str, request: Request, user: User, table: Annotated[str, Query(max_length=200)]):
    _, actor = await scoped(workspace, request, user)
    response = await _raw(request, user, f"/v1/workspaces/{actor.route_id}/recipe", {"table": table}, "text/plain")
    return PlainTextResponse(response.text, headers={"Content-Disposition": f'attachment; filename="{table.split(".")[-1]}_recipe.py"'})


@router.get("/sources")
async def list_sources(request: Request, user: User):
    gateway = request.app.state.experience.gateway
    listed = await gateway.request("GET", f"{gateway.backend_url}/v1/sources", user.token)
    return {**listed, "client": _client_setup(request)}


@router.post("/sources")
async def connect_source(body: SourceCreate, request: Request, user: User):
    gateway = request.app.state.experience.gateway
    return await gateway.request("POST", f"{gateway.backend_url}/v1/sources", user.token, json=body.model_dump())


@router.delete("/sources/{workspace}")
async def disconnect_source(workspace: str, request: Request, user: User):
    _, actor = await scoped(workspace, request, user)
    gateway = request.app.state.experience.gateway
    return await gateway.request("DELETE", f"{gateway.backend_url}/v1/sources/{actor.route_id}", user.token)


@router.post("/{workspace}/synapse-server")
async def rebuild_synapse_server(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    gateway = experience.gateway
    return await gateway.request("POST", f"{gateway.backend_url}/v1/workspaces/{actor.route_id}/synapse-server",
                                 user.token, json={})


@router.get("/{workspace}/access")
async def my_access(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    access = await experience.gateway.request("GET", experience.gateway.route(actor, "access"), user.token)
    requests = await experience.gateway.request("GET", experience.gateway.route(actor, "access-requests"), user.token)
    return {**access, "requests": requests["requests"]}


@router.post("/{workspace}/access-requests")
async def request_access(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    body = await request.json()
    return await experience.gateway.request("POST", experience.gateway.route(actor, "access-requests"), user.token,
                                            json={k: str(body[k])[:300] for k in ("table", "column", "reason") if body.get(k)})


@router.post("/{workspace}/saved-tools")
async def save_tool(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    body = await request.json()
    payload = {"name": str(body.get("name", ""))[:80], "question": str(body.get("question", ""))[:300],
               "tool": str(body.get("tool", ""))[:120],
               "arguments": body.get("arguments") if isinstance(body.get("arguments"), dict) else {}}
    return await experience.gateway.request("POST", experience.gateway.route(actor, "saved-tools"), user.token, json=payload)


@router.delete("/{workspace}/saved-tools/{slug}")
async def remove_saved_tool(workspace: str, slug: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    route = experience.gateway.route(actor, f"saved-tools/{quote(slug, safe='')}")
    return await experience.gateway.request("DELETE", route, user.token)


@router.post("/{workspace}/access-requests/{request_id}")
async def decide_access(workspace: str, request_id: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    body = await request.json()
    route = experience.gateway.route(actor, f"access-requests/{quote(request_id, safe='')}")
    return await experience.gateway.request("POST", route, user.token, json={"decision": str(body.get("decision", ""))})


@router.get("/{workspace}/members")
async def list_members(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.request("GET", experience.gateway.route(actor, "members"), user.token)


@router.post("/{workspace}/members")
async def invite_member(workspace: str, body: Invite, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.request("POST", experience.gateway.route(actor, "members"), user.token,
                                            json=body.model_dump())


@router.delete("/{workspace}/members/{member}")
async def remove_member(workspace: str, member: str, request: Request, user: User):
    if not re.fullmatch(r"[A-Za-z0-9_.@-]{1,120}", member):
        raise ServiceError(422, "invalid_id", "Unknown member.")
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.request("DELETE", experience.gateway.route(actor, f"members/{member}"), user.token)


@router.get("/{workspace}/subscriptions")
async def list_subscriptions(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.request("GET", experience.gateway.route(actor, "subscriptions"), actor.token)


@router.post("/{workspace}/subscriptions")
async def subscribe(workspace: str, body: Subscribe, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.subscribe(actor, body.thread_id, body.question_id, body.frequency,
                                      body.alert.model_dump() if body.alert else None)


@router.delete("/{workspace}/subscriptions/{subscription_id}")
async def unsubscribe(workspace: str, subscription_id: Id, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.request(
        "DELETE", experience.gateway.route(actor, f"subscriptions/{subscription_id}"), actor.token)


@router.get("/{workspace}/reports/{question_id}")
async def download(workspace: str, question_id: Id, thread_id: Id, request: Request, user: User):
    return await report(workspace, question_id, thread_id, request, f"Bearer {user.token}")


@router.get("/{workspace}/activity")
async def activity(workspace: str, request: Request, user: User, after: Annotated[int, Query(ge=0)] = 0):
    experience, actor = await scoped(workspace, request, user)
    return await experience.activity(actor, after)


@router.get("/{workspace}/curator/{collection}")
async def curator(workspace: str, collection: Literal["proposals", "evaluations"], request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.curate(actor, "GET", collection)


@router.post("/{workspace}/curator/runs")
@router.post("/{workspace}/curator/schedule")
async def run(workspace: str, body: Run | Schedule, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    endpoint = request.url.path.rsplit("/", 1)[-1]
    if (endpoint == "schedule") != isinstance(body, Schedule):
        raise ServiceError(422, "invalid_operation", "Select a supported workflow.")
    return await experience.gateway.curate(actor, "POST", endpoint, body.model_dump())


@router.get("/{workspace}/curator/operations/{operation_id}")
async def operation(workspace: str, operation_id: Id, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.curate(actor, "GET", f"operations/{operation_id}")


@router.post("/{workspace}/curator/proposals/{proposal_id}")
async def review(workspace: str, proposal_id: Id, body: ProposalDecision, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.curate(actor, "POST", f"proposals/{proposal_id}/decisions", body.model_dump())


class RehearsalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempt_id: Id
    correlation_id: Id


@router.post("/{workspace}/curator/proposals/{proposal_id}/rehearsals")
async def rehearse(workspace: str, proposal_id: Id, body: RehearsalRequest, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.curate(actor, "POST", f"proposals/{proposal_id}/rehearsals", body.model_dump())


class ExampleSuggestion(Run):
    question: Annotated[str, Field(min_length=3, max_length=500)]
    sql: Annotated[str, Field(min_length=8, max_length=4000)]


@router.post("/{workspace}/examples")
async def suggest_example(workspace: str, body: ExampleSuggestion, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.curate(actor, "POST", "examples", body.model_dump())


@router.get("/{workspace}/recommendations")
async def recommendations(workspace: str, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return {"recommendations": await experience.recommendations(actor)}


@router.get("/{workspace}/packs/{name}")
async def pack(workspace: str, name: Literal["retail", "bfsi"], request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.curate(actor, "GET", f"packs/{name}")


@router.post("/{workspace}/packs/{name}")
async def import_pack(workspace: str, name: Literal["retail", "bfsi"], body: Run, request: Request, user: User):
    experience, actor = await scoped(workspace, request, user)
    return await experience.gateway.curate(actor, "POST", f"packs/{name}/proposals", body.model_dump())


@router.post("/servicenow/decision")
async def service_now(body: ServiceNowDecision, request: Request, user: User):
    handler = getattr(request.app.state, "servicenow_decision", None)
    if not handler:
        raise ServiceError(503, "integration_unavailable", "ServiceNow is not configured for this deployment.")
    return await handler(body, f"Bearer {user.token}")


def install_web(app):
    @app.middleware("http")
    async def prevent_private_caching(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/workspace/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    async def home():
        return FileResponse(WEB / "index.html", headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                       "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            "Referrer-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
        })

    @app.get("/workspace/sign-in")
    async def sign_in():
        if fixture_mode() or local_mode():
            return RedirectResponse("/")
        response = RedirectResponse("/chat/auth/oauth/azure-ad")
        response.set_cookie("synapseiq_web_login", "1", max_age=180, httponly=True, samesite="lax")
        return response

    @app.get("/chat/login/callback")
    async def sign_in_return(request: Request):
        from_web = request.cookies.get("synapseiq_web_login") == "1"
        response = RedirectResponse("/" if from_web else "/chat/")
        if from_web:
            response.delete_cookie("synapseiq_web_login")
        return response

    app.include_router(router)
    app.mount("/workspace/assets", StaticFiles(directory=WEB), name="workspace-assets")
