"""SynapseIQ REST and Streamable HTTP MCP entry point."""
import asyncio
import base64
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from datetime import datetime
import json
import logging
import math
import os
import secrets
from pathlib import Path
import time
from typing import Literal
import uuid

import anyio
from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.exceptions import RequestValidationError
from mcp import types
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from backend import records
from backend.adapters import FIXTURES, Fixture
from backend.accounts import Accounts
from backend.sources import Router, Sources
from backend.datasets import Datasets, python_recipe
from backend.auth import TOKEN_PREFIX, TOKEN_ROLES, Auth, PolicyError, identifier, require, token_digest
from mcp_server.catalog import Catalog, sql_name
from mcp_server.relationships import RETAIL_VIEWS, sources_allowed
from mcp_server.subscriptions import Subscriptions
from mcp_server.release import Rehearsals, release_policy
from mcp_server.tools import WORKSPACE_ROLES, Tools
from storage.store import Store, canonical, now


logger = logging.getLogger("synapseiq")
logging.getLogger("mcp.server").setLevel(logging.ERROR)
# A client closing its Streamable HTTP session ends the standalone SSE writer with ClosedResourceError,
# logged as an ERROR with a traceback per request. It is expected and buries real failures.
logging.getLogger("mcp.server.streamable_http").setLevel(logging.CRITICAL)


def route_id(workspace):
    if "/" not in workspace:
        return workspace
    return "~" + base64.urlsafe_b64encode(workspace.encode()).decode().rstrip("=")


def timestamp(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo:
            return int(stamp.timestamp())
    except (AttributeError, ValueError, OverflowError):
        pass
    raise PolicyError(422, "invalid_timestamp", "Use an ISO date and time with a timezone.")


def reviewed_view_metadata(value):
    require(isinstance(value, dict) and set(value) == {"source", "group_by", "metrics"},
            422, "invalid_event", "Invalid reviewed view metadata.")
    source, grouping, metrics = value["source"], value["group_by"], value["metrics"]
    require(isinstance(source, str) and source.startswith("curated.") and sql_name(source.split(".", 1)[1])
            and isinstance(grouping, list) and len(grouping) <= 8 and all(sql_name(item) for item in grouping)
            and isinstance(metrics, dict) and 1 <= len(metrics) <= 12
            and all(sql_name(alias) and sql_name(column) for alias, column in metrics.items()),
            422, "invalid_event", "Invalid reviewed view metadata.")
    require(len(set(grouping)) == len(grouping) and not set(grouping) & metrics.keys(),
            422, "invalid_event", "Reviewed view fields must be distinct.")
    return value


def event_payload(body, workspace):
    require(isinstance(body, dict) and len(body) <= 12, 422, "invalid_event", "Invalid catalog event.")
    required = {"event_id", "workspace_id", "event_type", "source_run_id", "correlation_id"}
    require(required <= body.keys() and body["workspace_id"] == workspace, 422,
            "invalid_event", "Required catalog event fields are missing.")
    values = {key: identifier(body[key]) for key in required - {"workspace_id"}}
    values["workspace_id"] = workspace
    kind = values["event_type"]
    require(kind in {"dataset.published", "dataset.updated", "dataset.removed", "model.registered", "model.drift",
                     "job.result_published", "dataset_updated", "dataset_removed", "model_updated", "model_removed",
                     "refresh", "semantic_updated", "semantic_rolled_back",
                     "fixture.view_published", "fixture.view_removed"},
            422, "invalid_event", "Unknown catalog event type.")
    if asset := body.get("asset"):
        require(isinstance(asset, dict), 422, "invalid_event", "Invalid catalog asset.")
        asset_kind = asset.get("kind")
        require(asset_kind in {"dataset", "model", "job"}, 422, "invalid_event", "Invalid catalog asset kind.")
        name = identifier(asset.get("name"))
        if asset_kind == "dataset":
            schema = identifier(asset.get("schema"))
            value = f"{schema}.{name}"
        else:
            value = name
        asset_id = asset.get("id", "")
        require(isinstance(asset_id, str) and 1 <= len(asset_id) <= 512,
                422, "invalid_event", "Invalid catalog asset identity.")
        values["asset_id"] = asset_id
        values["object_id"] = asset_id if asset_kind == "model" and workspace.startswith("/") else value
        if "reviewed_view" in asset:
            require(asset_kind == "dataset" and asset.get("schema") == "copilot_views",
                    422, "invalid_event", "Reviewed view metadata requires a curated publication.")
            values["reviewed_view"] = reviewed_view_metadata(asset["reviewed_view"])
        if asset.get("version"):
            values["version"] = identifier(asset["version"])
        raw_lineage = asset.get("lineage")
        if isinstance(raw_lineage, list):
            values["lineage"] = [records.scrub_text(item) for item in raw_lineage[:10]
                                 if isinstance(item, str) and len(item) <= 512]
        if kind == "model.drift" and isinstance(asset.get("drift"), dict):
            values["drift"] = {feature: score for feature, score in list(asset["drift"].items())[:64]
                               if sql_name(feature) and type(score) in (int, float) and 0 <= score < math.inf}
    elif "object_id" in body:
        values["object_id"] = identifier(body["object_id"])
    if "actor" in body:
        values["source_actor"] = identifier(body["actor"])
    if "published_at" in body:
        values["occurred_at"] = timestamp(body["published_at"])
    elif "occurred_at" in body:
        require(type(body["occurred_at"]) is int and 0 <= body["occurred_at"] <= now() + 300,
                422, "invalid_timestamp", "Invalid event timestamp.")
        values["occurred_at"] = body["occurred_at"]
    if values.get("occurred_at"):
        require(values["occurred_at"] <= now() + 300, 422, "invalid_timestamp", "Event timestamp is in the future.")
    if kind == "fixture.view_published":
        require(isinstance(body.get("definition"), dict), 422, "invalid_event", "A view definition is required.")
        values["definition"] = body["definition"]
    if "release" in body:
        release = body["release"]
        require(isinstance(release, dict) and len(release) <= 6
                and set(release) <= {"proposal_id", "rehearsal_id", "expected_revision", "kind"}
                and all(isinstance(v, str) and len(v) <= 200 for v in release.values()),
                422, "invalid_event", "Invalid release binding.")
        values["release"] = dict(release)
    return values


TOKEN_SPACE = "_access_tokens"
SPACE_SOURCES = "_sources"


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=6, max_length=254)
    password: str = Field(min_length=1, max_length=200)
    name: str = Field(default="", max_length=80)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class DatasetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spec: dict


class CsvImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=40)
    csv: str = Field(min_length=3)
    key: str | None = Field(default=None, max_length=60)


class Prepare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table: str = Field(min_length=3, max_length=200)
    target: str | None = Field(default=None, max_length=128)
    exclude: list[str] = Field(default_factory=list, max_length=100)
    test_share: int = Field(default=20, ge=5, le=50)


class SourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=40)
    url: str = Field(min_length=12, max_length=500)
    schemas: str = Field(default="", max_length=200, pattern=r"^[A-Za-z0-9_, ]*$")


class InviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=6, max_length=254)
    role: str = Field(default="analyst", pattern="^(analyst|owner)$")


class ColumnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table: str = Field(max_length=200)
    column: str | None = Field(default=None, max_length=200)  # none: share the whole table ("unlock")
    reason: str = Field(default="", max_length=300)


class SavedTool(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80)
    question: str = Field(min_length=3, max_length=300)
    tool: str = Field(max_length=120)
    arguments: dict = Field(default_factory=dict)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str = Field(max_length=20)


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60, pattern=r"^[\w .:/()-]+$")
    days: int = Field(default=30, ge=1, le=90)


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Call(Envelope):
    arguments: dict = Field(default_factory=dict)
    approval_id: str | None = None


class Decision(Envelope):
    decision: Literal["approved", "declined"]


class Record(Envelope):
    id: str
    data: dict
    expected_version: int | None = Field(default=None, ge=0)


class RequestLimits:
    """Bound the complete body, including chunked uploads, before parsing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        upstream = receive
        if scope["method"] == "POST":
            body = bytearray()
            while True:
                message = await upstream()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > 256_000:
                    error = PolicyError(413, "request_size", "Request is too large.")
                    await JSONResponse(error.payload(str(uuid.uuid4())), status_code=413)(scope, upstream, send)
                    return
                if not message.get("more_body"):
                    break
            delivered = False

            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await upstream()

        async def send_headers(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                cid = scope.get("state", {}).get("correlation")
                if cid:
                    headers.append((b"x-correlation-id", cid.encode()))
                headers.append((b"cache-control", b"no-store"))
            await send(message)

        await self.app(scope, receive, send_headers)


class DynamicServer(Server):
    def create_initialization_options(self, notification_options=None, experimental_capabilities=None):
        return super().create_initialization_options(NotificationOptions(tools_changed=True), experimental_capabilities)


def discovery_limits(profile, roles):
    if "evaluator" not in roles:
        return 120, 60
    if profile == "fixture":
        return 4000, 2000
    return 1000, 500


def create_app(settings=None, adapter=None):
    profile = os.environ.get("SYNAPSEIQ_PROFILE", "fixture")
    if profile not in {"fixture", "azure"}:
        raise ValueError("Invalid SYNAPSEIQ_PROFILE")
    if settings is None:

        path = os.environ.get("SYNAPSEIQ_WORKSPACES_FILE")
        raw_settings = os.environ.get("SYNAPSEIQ_WORKSPACES_JSON")
        settings = json.loads(raw_settings or Path(path or FIXTURES / "workspaces.json").read_text())
        if profile == "azure" and not (path or raw_settings):
            raise ValueError("Azure mode requires a workspace configuration file")
    settings = {workspace: value for workspace, value in settings.items()}
    aliases = {route_id(workspace): workspace for workspace in settings}
    if len(aliases) != len(settings) or any(
        not entry["allowed_schemas"] or not 1 <= entry.get("max_rows", 1000) <= 1000
        for entry in settings.values()
    ):
        raise ValueError("Invalid workspace configuration or limits")
    database = os.environ.get("SYNAPSEIQ_DATABASE_URL", "sqlite:///backend/synapseiq.sqlite")
    if profile == "azure" and not database.startswith("postgresql+psycopg://"):
        raise ValueError("Azure mode requires a Postgres database")
    auth = Auth(profile)
    store = Store(database)

    def lookup_token(digest_value):
        with store.engine.connect() as conn:
            found = store.record(conn, TOKEN_SPACE, "access_tokens", digest_value)
        return found["data"] if found else None
    auth.token_lookup = lookup_token
    accounts = Accounts(store)
    if accounts.enabled:
        auth.session_lookup = accounts.session
        auth.account_grants = accounts.grants
    if adapter is None and os.environ.get("SYNAPSEIQ_WAREHOUSE_URL"):
        from backend.warehouse import Warehouse
        adapter = Warehouse(os.environ["SYNAPSEIQ_WAREHOUSE_URL"])
    if adapter is None and profile == "azure":
        raise ValueError("Entra ID (azure) mode requires SYNAPSEIQ_WAREHOUSE_URL for the PostgreSQL warehouse")
    source = Router(adapter or Fixture())
    source.store = store
    interval = max(1, int(os.environ.get("SYNAPSEIQ_POLL_SECONDS", "300")))
    catalog = Catalog(store, source, settings, max(interval * 3, 10))
    tools = Tools(catalog, source, store, settings)
    sources = Sources(store, settings, aliases, source, catalog, database, route_id, auth)
    auth.membership_lookup = sources.memberships
    datasets = Datasets(sources, store, catalog)
    subscriptions = Subscriptions(store, tools, auth)
    rehearsals = Rehearsals(store, auth, settings, Path(os.environ.get(
        "SYNAPSEIQ_FIXTURE_CATALOG", Path(__file__).resolve().parent / "fixtures/catalog.json")))
    server = DynamicServer("synapseiq")
    manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=False)
    sessions = {}
    stream_sessions = {}

    def resolve(value):
        result = value if value in settings else aliases.get(value)
        require(result, 404, "workspace_unavailable", "Workspace unavailable.")
        return result

    def workspace_access(request, workspace, *roles):
        key = resolve(workspace)
        who = auth.authenticate(request.headers.get("Authorization"))
        who.access(key, *roles)
        return key, who

    def correlation(request):
        if not hasattr(request.state, "correlation"):
            request.state.correlation = identifier(request.headers.get("X-Correlation-ID", str(uuid.uuid4())))
        return request.state.correlation

    def list_tools(request, workspace, who):
        limits = discovery_limits(profile, who.access(workspace).roles)
        store.rate_limit(workspace, who.actor, "discovery", *limits, "discovery")
        return tools.list(workspace, who)

    async def notify(workspace):
        for session_id, (session, who, previous) in list(stream_sessions.items()):
            if session_id not in sessions or (who.expires_at is not None and who.expires_at <= now()):
                stream_sessions.pop(session_id, None)
                continue
            if sessions[session_id][1] != workspace:
                continue
            try:
                # Re-evaluate the scoped revision so restricted changes do not leak.
                revision = (await run_in_threadpool(tools.list, workspace, who))["revision"]
                if revision != previous:
                    with anyio.fail_after(2):
                        await session.send_tool_list_changed()
                    stream_sessions[session_id] = (session, who, revision)
            except (PolicyError, TimeoutError, anyio.BrokenResourceError, anyio.ClosedResourceError):
                stream_sessions.pop(session_id, None)

    async def poll():
        while True:
            for key, owner in list(sessions.items()):
                if now() - owner[2] > 1200:
                    async def discard(_):
                        pass

                    scope = {"type": "http", "method": "DELETE", "path": "/mcp",
                             "headers": [(b"mcp-session-id", key.encode())]}
                    try:
                        await manager.handle_request(scope, None, discard)
                    except Exception:
                        logger.warning("mcp_session_cleanup_failed")
                    sessions.pop(key, None)
                    stream_sessions.pop(key, None)
            for workspace in settings:
                try:
                    await run_in_threadpool(catalog.refresh, workspace)
                    await notify(workspace)
                except Exception:
                    logger.warning("catalog_refresh_failed", extra={"workspace": workspace})
            try:
                await run_in_threadpool(store.prune)
            except Exception:
                logger.warning("rate_window_cleanup_failed")
            await asyncio.sleep(interval)

    @asynccontextmanager
    async def lifespan(_):
        if os.environ.get("SYNAPSEIQ_MIGRATE", "1") == "1":
            await run_in_threadpool(store.migrate)
        await run_in_threadpool(sources.load)  # databases connected from the web, after a restart
        async with manager.run():
            task = asyncio.create_task(poll())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        await run_in_threadpool(store.engine.dispose)

    app = FastAPI(title="SynapseIQ governed backend", version="1", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.catalog, app.state.tools = store, catalog, tools

    app.add_middleware(RequestLimits)

    @app.exception_handler(PolicyError)
    async def policy_error(request, exc):
        cid = getattr(request.state, "correlation", str(uuid.uuid4()))
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else {}
        if exc.status not in (401, 403):
            logger.warning("request failed method=%s path=%s status=%s code=%s correlation_id=%s",
                           request.method, request.url.path, exc.status, exc.code, cid)
        if exc.status == 429:
            headers["Retry-After"] = str(exc.details["retry_after"])
        return JSONResponse(exc.payload(cid), status_code=exc.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return await policy_error(request, PolicyError(422, "invalid_request", "Request does not match its schema."))

    @app.exception_handler(Exception)
    async def server_error(request, exc):
        logger.error("backend_request_failed", extra={"failure_type": type(exc).__name__})
        return await policy_error(request, PolicyError(503, "backend_unavailable", "The backend could not finish this request."))

    @app.get("/health")
    def health():
        return {"status": "ok", "profile": profile}

    @app.get("/ready")
    def ready(response: Response):
        available = all((snapshot := store.snapshot(workspace)) and now() - snapshot["checked_at"] <= catalog.max_age
                        for workspace in settings)
        response.status_code = 200 if available else 503
        return {"status": "ready" if available else "waiting"}

    @app.get("/v1/accounts/config")
    def accounts_config():
        """Whether self-serve sign-up is open, and which email domains may use it."""
        return {"signup": accounts.enabled, "domains": sorted(accounts.domains)}

    @app.post("/v1/accounts/signup")
    def signup(body: SignupRequest, request: Request):
        """Create a self-serve account in the workspaces this deployment opens for sign-up."""
        return accounts.signup(body.email, body.password, body.name, correlation(request))

    @app.post("/v1/accounts/login")
    def login(body: LoginRequest, request: Request):
        """Exchange email and password for a session bearer (shown once, stored as a hash, expires in 12 hours)."""
        require(accounts.enabled, 404, "signup_disabled", "Self-serve accounts are not enabled on this deployment.")
        return accounts.login(body.email, body.password, correlation(request))

    @app.post("/v1/accounts/logout")
    def logout(request: Request):
        """End the caller's session bearer."""
        scheme, _, token = (request.headers.get("Authorization") or "").partition(" ")
        if scheme.lower() == "bearer" and token.startswith("siq_ses_"):
            accounts.logout(token, correlation(request))
        return {"signed_out": True}

    def person(request):
        """A signed-in person (not a service, not a personal access token)."""
        who = auth.authenticate(request.headers.get("Authorization"))
        require(who.user and not who.via_token, 403, "forbidden", "Sign in as a person to manage data and members.")
        return who

    def owner(request, workspace):
        key = resolve(workspace)
        who = person(request)
        who.access(key, "reviewer")
        return key, who

    @app.get("/v1/sources")
    def list_sources(request: Request):
        """Databases the caller connected."""
        return {"sources": sources.mine(person(request).actor)}

    @app.post("/v1/sources")
    async def connect_source(body: SourceRequest, request: Request):
        """Connect a PostgreSQL database: discover tables, withhold PII columns, create a workspace you own."""
        who = person(request)
        store.rate_limit(SPACE_SOURCES, who.actor, "connect", 10, 10, "connect")
        found = await run_in_threadpool(accounts.email_for, who.actor)
        made = await run_in_threadpool(sources.connect, who.actor, found or who.actor, body.name, body.url,
                                       [s.strip() for s in body.schemas.split(",") if s.strip()], correlation(request))
        return made

    @app.delete("/v1/sources/{workspace}")
    def disconnect_source(workspace: str, request: Request):
        """Disconnect a database you connected; its workspace disappears for every member."""
        key = resolve(workspace)
        sources.disconnect(key, person(request).actor, correlation(request))
        return {"disconnected": key}

    # Datasets: combine owned databases, upload CSV, prepare for ML (backend/datasets.py) ------------------------
    def owned_by(who):
        return set(sources.owned(who.actor))

    @app.get("/v1/datasets")
    async def list_datasets(request: Request):
        """Your datasets, and the tables of every database you own that can feed a new one."""
        who = person(request)
        mine = owned_by(who)
        return {"enabled": datasets.enabled(), "datasets": datasets.mine(who.actor, mine),
                "sources": await run_in_threadpool(datasets.catalog_for, sorted(mine))}

    @app.post("/v1/datasets/preview")
    async def preview_dataset(body: DatasetSpec, request: Request):
        """Check a dataset spec against your access and show the first rows, row counts and how well joins matched."""
        who = person(request)
        store.rate_limit(SPACE_SOURCES, who.actor, "dataset_preview", 30, 30, "dataset_preview")
        return await run_in_threadpool(datasets.preview, body.spec, owned_by(who))

    @app.post("/v1/datasets")
    async def create_dataset(body: DatasetSpec, request: Request):
        """Build the dataset in the managed database and register it as a workspace you own; Synapse builds its server."""
        who = person(request)
        store.rate_limit(SPACE_SOURCES, who.actor, "dataset_create", 10, 10, "dataset_create")
        email = await run_in_threadpool(accounts.email_for, who.actor)
        return await run_in_threadpool(datasets.create, body.spec, owned_by(who), who.actor, email or who.actor,
                                       correlation(request))

    @app.post("/v1/datasets/csv")
    async def import_csv(body: CsvImport, request: Request):
        """Upload a CSV as a new dataset: columns named and typed, a primary key added, personal columns withheld."""
        who = person(request)
        store.rate_limit(SPACE_SOURCES, who.actor, "dataset_create", 10, 10, "dataset_create")
        email = await run_in_threadpool(accounts.email_for, who.actor)
        return await run_in_threadpool(datasets.import_csv, body.name, body.csv, body.key, who.actor,
                                       email or who.actor, correlation(request))

    @app.delete("/v1/datasets/{workspace}")
    async def delete_dataset(workspace: str, request: Request):
        key, who = owner(request, workspace)
        await run_in_threadpool(datasets.remove, key, who.actor, correlation(request))
        return {"deleted": key}

    @app.get("/v1/workspaces/{workspace}/csv")
    async def export_table(workspace: str, request: Request, table: str = Query(max_length=200)):
        """Owners: every non-personal column of one table as CSV (up to SYNAPSEIQ_DATASET_MAX_ROWS rows)."""
        key, who = owner(request, workspace)
        store.rate_limit(SPACE_SOURCES, who.actor, "export", 20, 20, "export")
        withheld = set(settings.get(key, {}).get("pii", {}).get(table, []))
        rows = await run_in_threadpool(datasets.export_csv, key, table, withheld)
        name = table.replace(".", "_")
        return StreamingResponse(rows, media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})

    @app.get("/v1/workspaces/{workspace}/prepare")
    async def prepare_plan(workspace: str, request: Request, table: str = Query(max_length=200),
                           target: str | None = Query(default=None, max_length=128),
                           exclude: str = Query(default="", max_length=2000)):
        """Profile a dataset table and propose an explained ML-preparation recipe (nothing is written)."""
        key, _ = owner(request, workspace)
        profile = await run_in_threadpool(datasets.profile, key, table)
        return {"profile": profile, "recipe": datasets.recipe(profile, target or None,
                                                              [c for c in exclude.split(",") if c])}

    @app.post("/v1/workspaces/{workspace}/prepare")
    async def prepare_apply(body: Prepare, workspace: str, request: Request):
        """Apply the recipe (recomputed here, never taken from the client): writes <table>_ml and rebuilds the server."""
        key, who = owner(request, workspace)
        store.rate_limit(SPACE_SOURCES, who.actor, "dataset_create", 10, 10, "dataset_create")
        profile = await run_in_threadpool(datasets.profile, key, body.table)
        recipe = datasets.recipe(profile, body.target, body.exclude, body.test_share)
        result = await run_in_threadpool(datasets.apply_recipe, key, recipe, who.actor, correlation(request))
        sources.forget_columns(key)
        await run_in_threadpool(sources.build_server, key, who.actor, True)
        await run_in_threadpool(catalog.refresh, key)
        return result

    @app.get("/v1/workspaces/{workspace}/recipe", response_class=PlainTextResponse)
    def recipe_code(workspace: str, request: Request, table: str = Query(max_length=200)):
        """The fitted preparation recipe for <table>_ml as pandas code."""
        key, _ = owner(request, workspace)
        found = datasets.lineage(key) or {}
        recipe = found.get(f"recipe:{table.split('.', 1)[-1]}")
        require(recipe, 404, "not_prepared", "That table hasn't been prepared yet.")
        return python_recipe(recipe)

    @app.get("/v1/workspaces/{workspace}/synapse-server")
    def synapse_server(workspace: str, request: Request):
        """This workspace's own Synapse-built MCP server: status, tools and the file an MCP client runs."""
        key, _ = workspace_access(request, workspace, *WORKSPACE_ROLES)
        return {"workspace": key, "server": sources.servers.status(key)}

    @app.post("/v1/workspaces/{workspace}/synapse-server")
    async def rebuild_synapse_server(workspace: str, request: Request):
        """Owners: rebuild this workspace's MCP server with `synapse build --discover` after the schema changes."""
        key, who = owner(request, workspace)
        store.rate_limit(SPACE_SOURCES, who.actor, "synapse_build", 6, 6, "synapse_build")
        status = sources.servers.status(key)
        server = await run_in_threadpool(sources.build_server, key, who.actor, bool(status and status.get("tools")))
        await run_in_threadpool(catalog.refresh, key)  # new tables become governed tools at the same time
        return {"workspace": key, "server": server}

    @app.get("/v1/workspaces/{workspace}/saved-tools")
    def list_saved_tools(workspace: str, request: Request):
        """Questions saved as tools in this workspace's Synapse server."""
        key, _ = workspace_access(request, workspace, *WORKSPACE_ROLES)
        return {"tools": sources.saved_tools(key)}

    @app.post("/v1/workspaces/{workspace}/saved-tools")
    async def save_tool(body: SavedTool, request: Request, workspace: str):
        """Owners: save an answered question as a named tool; Synapse rebuilds the server with --discover."""
        key, who = owner(request, workspace)
        require(sources._source(key), 409, "not_connected", "Saved tools are for connected databases.")
        require(body.tool.startswith(("query_", "describe_")) or body.tool == "run_readonly_sql", 422, "read_only",
                "Only questions answered by reading data can be saved as tools.")
        store.rate_limit(SPACE_SOURCES, who.actor, "save_tool", 10, 10, "save_tool")
        cid = correlation(request)
        # Run it once now: the arguments must match the tool's schema and the owner's access.
        await run_in_threadpool(tools.execute, key, who, identifier(body.tool), body.arguments, cid, cid, None)
        return await run_in_threadpool(sources.save_tool, key, body.name, body.question, identifier(body.tool),
                                       body.arguments, who.actor, cid)

    @app.delete("/v1/workspaces/{workspace}/saved-tools/{slug}")
    async def remove_saved_tool(workspace: str, slug: str, request: Request):
        key, who = owner(request, workspace)
        await run_in_threadpool(sources.remove_tool, key, identifier(slug), who.actor, correlation(request))
        return {"removed": slug}

    @app.get("/v1/workspaces/{workspace}/saved/{slug}")
    def run_saved_tool(workspace: str, slug: str, request: Request):
        """Run a saved question (a tool in this workspace's Synapse server) on current data under the caller's access."""
        key, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        saved = sources.saved_tool(key, identifier(slug))
        cid = correlation(request)
        return {**tools.execute(key, who, saved["tool"], saved["arguments"], cid, cid, None),
                "saved_tool": {"slug": saved["slug"], "question": saved["question"]}}

    @app.get("/v1/workspaces/{workspace}/unlockable")
    async def unlockable(workspace: str, request: Request):
        """Tables in this connected database that aren't shared yet; ask for one with POST …/access-requests {table}."""
        key, _ = workspace_access(request, workspace, *WORKSPACE_ROLES)
        return {"tables": await run_in_threadpool(sources.unlockable, key)}

    @app.get("/v1/workspaces/{workspace}/access-requests")
    def list_access_requests(workspace: str, request: Request):
        """Column access requests: owners see every request, others see their own."""
        key, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        return {"requests": sources.access_requests(key, who.actor, "reviewer" in who.grants[key].roles)}

    @app.post("/v1/workspaces/{workspace}/access-requests")
    async def request_access(body: ColumnRequest, request: Request, workspace: str):
        """Ask the workspace owner to release one column that was withheld as personal data."""
        key, _ = workspace_access(request, workspace, *WORKSPACE_ROLES)
        who = person(request)
        store.rate_limit(SPACE_SOURCES, who.actor, "access_request", 10, 10, "access_request")
        email = await run_in_threadpool(accounts.email_for, who.actor)
        if body.column is None:
            return await run_in_threadpool(sources.request_table, key, body.table, body.reason, who.actor,
                                           email or who.actor, who.grants[key].roles, correlation(request))
        return await run_in_threadpool(sources.request_column, key, body.table, body.column, body.reason, who.actor,
                                       email or who.actor, correlation(request))

    @app.post("/v1/workspaces/{workspace}/access-requests/{request_id}")
    async def decide_access(workspace: str, request_id: str, body: Decision, request: Request):
        """Owners: approve (release the column and rebuild the Synapse server) or decline a request."""
        key, who = owner(request, workspace)
        return await run_in_threadpool(sources.decide_request, key, identifier(request_id), body.decision, who.actor,
                                       correlation(request))

    @app.get("/v1/workspaces/{workspace}/members")
    def list_members(workspace: str, request: Request):
        """People invited to this workspace (owners only)."""
        key, _ = owner(request, workspace)
        return {"members": sources.members(key)}

    @app.post("/v1/workspaces/{workspace}/members")
    def invite_member(workspace: str, body: InviteRequest, request: Request):
        """Invite someone by email as analyst or owner; it applies when they sign up with that email (or at once)."""
        key, who = owner(request, workspace)
        return sources.invite(key, body.email, body.role, who.actor, correlation(request))

    @app.delete("/v1/workspaces/{workspace}/members/{member}")
    def remove_member(workspace: str, member: str, request: Request):
        """Remove an invited member's access."""
        key, who = owner(request, workspace)
        sources.remove_member(key, member, who.actor, correlation(request))
        return {"removed": member}

    @app.post("/v1/tokens")
    def create_token(body: TokenRequest, request: Request):
        """Issue a read-only personal access token for an AI tool or script (shown once, stored as a hash)."""
        who = auth.authenticate(request.headers.get("Authorization"))
        trace = correlation(request)
        require(who.user and not who.via_token, 403, "forbidden", "Sign in as a person to create access tokens.")
        active = [item for item in store.records(TOKEN_SPACE, "access_tokens", actor=who.actor, latest=True, limit=500)
                  if not item["data"].get("revoked") and item["data"]["expires_at"] > time.time()]
        require(len(active) < 10, 409, "token_limit", "Revoke an access token before creating another (10 active).")
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        record = {"actor": who.actor, "name": body.name, "created_at": time.time(),
                  "expires_at": time.time() + body.days * 86400, "hint": token[-4:], "revoked": False}
        with store.transaction() as conn:
            store.put(conn, TOKEN_SPACE, "access_tokens", token_digest(token), who.actor, trace, record)
        return {"token": token, "id": token_digest(token)[:16], **{k: record[k] for k in ("name", "created_at", "expires_at")},
                "roles": sorted(TOKEN_ROLES)}

    @app.get("/v1/tokens")
    def list_tokens(request: Request):
        """The caller's personal access tokens (never the secret)."""
        who = auth.authenticate(request.headers.get("Authorization"))
        correlation(request)
        require(who.user and not who.via_token, 403, "forbidden", "Sign in as a person to manage access tokens.")
        items = store.records(TOKEN_SPACE, "access_tokens", actor=who.actor, latest=True, limit=500)
        return {"tokens": [{"id": item["id"][:16], **{k: item["data"][k] for k in ("name", "created_at", "expires_at", "hint", "revoked")}}
                           for item in reversed(items)]}

    @app.delete("/v1/tokens/{token_id}")
    def revoke_token(token_id: str, request: Request):
        """Revoke one of the caller's personal access tokens immediately."""
        who = auth.authenticate(request.headers.get("Authorization"))
        trace = correlation(request)
        require(who.user and not who.via_token, 403, "forbidden", "Sign in as a person to manage access tokens.")
        require(len(token_id) == 16 and all(c in "0123456789abcdef" for c in token_id), 422, "invalid_id", "Unknown token.")
        items = [item for item in store.records(TOKEN_SPACE, "access_tokens", actor=who.actor, latest=True, limit=500)
                 if item["id"].startswith(token_id)]
        require(items, 404, "not_found", "Unknown token.")
        with store.transaction() as conn:
            store.put(conn, TOKEN_SPACE, "access_tokens", items[0]["id"], who.actor, trace,
                      {**items[0]["data"], "revoked": True}, expected_version=items[0]["version"])
        return {"id": token_id, "revoked": True}

    @app.get("/v1/workspaces")
    def workspaces(request: Request):
        """List the SynapseIQ workspaces this caller can use, with the caller's roles in each."""
        who = auth.authenticate(request.headers.get("Authorization"))
        correlation(request)
        return {"actor": who.actor, "user": who.user, "workspaces": [
            {"id": workspace, "route_id": route_id(workspace), "roles": sorted(grant.roles),
             **({"label": settings[workspace]["label"]} if settings[workspace].get("label") else {})}
            for workspace, grant in sorted(who.grants.items()) if workspace in settings
        ]}

    @app.get("/v1/workspaces/{workspace}/tools")
    def discover(workspace: str, request: Request):
        """List the governed SynapseIQ tools (datasets, views and ML models) this caller may use in a workspace."""
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        correlation(request)
        return list_tools(request, workspace, who)

    @app.get("/v1/workspaces/{workspace}/access")
    def my_access(workspace: str, request: Request):
        """Explain what this caller may see in a workspace: roles, row scope, withheld personal columns, row and cost limits, and which actions wait for approval."""
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        grant, config = who.grants[workspace], tools.config[workspace]
        return {"workspace": workspace, "roles": sorted(grant.roles),
                "row_scope": dict(grant.row_scopes) or None,
                "datasets": sorted(grant.datasets) if grant.datasets is not None else "all approved",
                "withheld_personal_columns": config.get("pii", {}),
                "limits": {"max_rows": config.get("max_rows", 1000),
                           "max_query_cost_usd": config.get("max_query_cost_usd", 1),
                           "max_scan_rows": config.get("max_scan_rows")},
                "needs_approval": sorted(config.get("operations", {})),
                "summary": (f"You are {', '.join(sorted(grant.roles))} in {workspace}"
                            + (f", limited to rows where {', '.join(f'{k} = {v}' for k, v in grant.row_scopes.items())}"
                               if grant.row_scopes else "") + ". Personal columns are never returned.")}

    @app.post("/v1/workspaces/{workspace}/tools/{name}")
    def call(workspace: str, name: str, call: Call, request: Request):
        """Run one governed SynapseIQ tool under the caller's role, row-scope, PII and approval policy."""
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        cid = correlation(request)
        request_key = identifier(request.headers.get("Idempotency-Key", cid))
        return tools.execute(workspace, who, identifier(name), call.arguments, cid, request_key, call.approval_id)

    @app.get("/v1/workspaces/{workspace}/subscriptions")
    def list_subscriptions(workspace: str, request: Request):
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        correlation(request)
        return subscriptions.list(workspace, who)

    @app.post("/v1/workspaces/{workspace}/subscriptions")
    async def create_subscription(workspace: str, request: Request):
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        cid = correlation(request)
        try:
            body = await request.json()
        except ValueError as exc:
            raise PolicyError(422, "invalid_subscription", "Send a JSON subscription.") from exc
        require(isinstance(body, dict), 422, "invalid_subscription", "Send a JSON subscription.")
        return await run_in_threadpool(subscriptions.create, workspace, who, body, cid)

    @app.delete("/v1/workspaces/{workspace}/subscriptions/{subscription_id}")
    def delete_subscription(workspace: str, subscription_id: str, request: Request):
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        return subscriptions.delete(workspace, who, subscription_id, correlation(request))

    @app.post("/v1/workspaces/{workspace}/subscriptions/run-due")
    def run_due_subscriptions(workspace: str, request: Request, force: bool = False):
        workspace, who = workspace_access(request, workspace, "curator")
        return subscriptions.run_due(workspace, who, correlation(request), force=force and profile == "fixture")

    @app.get("/v1/workspaces/{workspace}/releases/policy")
    def release_policy_route(workspace: str, request: Request):
        workspace, who = workspace_access(request, workspace, "curator", "reviewer", "approver")
        return release_policy(store, auth, workspace, settings[workspace])

    @app.post("/v1/workspaces/{workspace}/rehearsals")
    async def start_rehearsal(workspace: str, request: Request):
        require(profile == "fixture", 403, "forbidden", "Release rehearsal runs on the fixture profile.")
        workspace, who = workspace_access(request, workspace, "curator")
        try:
            body = await request.json()
        except ValueError as exc:
            raise PolicyError(422, "invalid_rehearsal", "Send a JSON rehearsal request.") from exc
        require(isinstance(body, dict), 422, "invalid_rehearsal", "Send a JSON rehearsal request.")
        return await run_in_threadpool(rehearsals.run, workspace, who, body, correlation(request))

    @app.get("/v1/workspaces/{workspace}/rehearsals/{rehearsal_id}")
    def get_rehearsal(workspace: str, rehearsal_id: str, request: Request):
        workspace, who = workspace_access(request, workspace)
        return rehearsals.get(workspace, who, rehearsal_id)

    @app.post("/admin/refresh")
    async def refresh(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            require(len(body) <= 64_000, 413, "request_size", "Notification is too large.")
        try:
            raw = json.loads(body)
        except (ValueError, RecursionError) as exc:
            raise PolicyError(422, "invalid_event", "Catalog event is invalid JSON.") from exc
        require(isinstance(raw, dict) and isinstance(raw.get("workspace_id"), str),
                422, "invalid_event", "Catalog event requires a workspace.")
        workspace = resolve(raw["workspace_id"])
        if request.headers.get("Authorization"):
            workspace, who = await run_in_threadpool(workspace_access, request, workspace, "notifier", "curator")
        else:
            who = auth.event_actor(workspace, request.headers.get("X-SynapseIQ-Timestamp", ""),
                                   request.headers.get("X-SynapseIQ-Signature", ""), bytes(body), time.time())
        event = event_payload(raw, workspace)
        request.state.correlation = event["correlation_id"]
        require(request.headers.get("Idempotency-Key", event["event_id"]) == event["event_id"]
                and request.headers.get("X-Correlation-ID", event["correlation_id"]) == event["correlation_id"],
                422, "invalid_event", "Event identifiers disagree with request headers.")
        if event["event_type"].startswith("fixture."):
            require(profile == "fixture", 403, "forbidden", "Synthetic publication is available only in fixture mode.")
            who.access(workspace, "curator")
        result = await run_in_threadpool(catalog.refresh, workspace, event, who.actor)
        await notify(workspace)
        return result

    @app.get("/v1/workspaces/{workspace}/events")
    def events(workspace: str, request: Request, after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200), since: str | None = None):
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        grant = who.access(workspace)
        correlation(request)
        rows = store.records(workspace, "catalog_events", after=after, limit=limit, since=timestamp(since) if since else None)
        visible_rows = []
        can_see_relationships = False
        visible_views = {}
        if any(change["object_id"] in RETAIL_VIEWS or change["object_id"].startswith("copilot_views.")
               for row in rows for change in row["data"]["changes"]):
            try:
                visible_views, _, _, _ = catalog.view(workspace, grant)
                can_see_relationships = sources_allowed(visible_views, grant.row_scopes)
            except PolicyError as exc:
                if exc.code != "catalog_stale":
                    raise
        for row in rows:
            data = row["data"]
            changes = []
            for change in data["changes"]:
                allowed = grant.datasets if change["kind"] == "datasets" else grant.models
                object_name = change["object_id"]
                if object_name.startswith("copilot_outputs."):
                    continue
                if object_name in RETAIL_VIEWS and not can_see_relationships:
                    continue
                if (object_name.startswith("copilot_views.") and change["change"] != "removed"
                        and object_name not in visible_views):
                    continue
                scoped = change["kind"] == "datasets" and grant.row_scopes
                allowed_scope = (not scoped or (change["scope"] in grant.row_scopes)
                                 or change["object_id"] in settings[workspace].get("public_datasets", []))
                if allowed_scope and (allowed is None or change["object_id"] in allowed or change["stable_id"] in allowed):
                    changes.append(change)
            event = data.get("event", {})
            object_id = event.get("object_id")
            known_ids = {entry["object_id"] for entry in changes}
            event_access = object_id in known_ids or event.get("event_type") == "model.drift" and (
                grant.models is None or object_id in grant.models)
            if changes or event_access:
                info = {key: value for key, value in event.items() if key not in {"reviewed_view", "definition"}} if event_access else {}
                visible_rows.append({"id": row["id"], "seq": row["seq"], "created_at": row["created_at"],
                                     "data": {"changes": changes, **info}, **info,
                                     "changes": changes, "workspace_id": workspace})
        return {"events": visible_rows, "next_after": rows[-1]["seq"] if rows else after}

    @app.get("/v1/workspaces/{workspace}/approvals")
    def list_approvals(workspace: str, request: Request, limit: int = Query(50, ge=1, le=100)):
        """List recent approval requests for paused governed jobs that this caller may see."""
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        return {"approvals": tools.approvals(workspace, who, limit)}

    @app.get("/v1/workspaces/{workspace}/approvals/{approval_id}")
    def get_approval(workspace: str, approval_id: str, request: Request):
        """Read one approval request: pending, approved or declined. Once approved, repeat the paused call with this approval_id."""
        workspace, who = workspace_access(request, workspace)
        return tools.approval(workspace, who, approval_id, correlation(request))

    @app.post("/v1/workspaces/{workspace}/approvals/{approval_id}")
    def decide(workspace: str, approval_id: str, decision: Decision, request: Request):
        workspace, who = workspace_access(request, workspace, "approver")
        return tools.approval(workspace, who, approval_id, correlation(request), decision.decision)

    @app.get("/v1/workspaces/{workspace}/records/{kind}")
    def read_records(workspace: str, kind: str, request: Request, id: str | None = None,
                     after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
                     since: str | None = None, status: str | None = None):
        workspace, who = workspace_access(request, workspace)
        correlation(request)
        rows = records.read(store, workspace, who, kind, record_id=identifier(id) if id else None,
                            after=after, limit=limit, since=timestamp(since) if since else None, status=identifier(status) if status else None)
        return {"records": rows, "next_after": rows[-1]["seq"] if len(rows) == limit and not id else None}

    @app.post("/v1/workspaces/{workspace}/records/{kind}")
    async def write_record(workspace: str, kind: str, record: Record, request: Request):
        workspace, who = await run_in_threadpool(workspace_access, request, workspace)
        result = await run_in_threadpool(records.write, store, workspace, who, kind, record.id, record.data,
                                         record.expected_version, correlation(request))
        if kind == "semantic":
            await notify(workspace)
        return result

    @app.get("/v1/workspaces/{workspace}/glossary")
    def glossary(workspace: str, request: Request):
        """Read reviewed business definitions and reviewer-verified example questions with SQL for tables this caller may read."""
        workspace, who = workspace_access(request, workspace, *WORKSPACE_ROLES)
        grant = who.access(workspace)
        allowed, _, _, _ = catalog.view(workspace, grant)
        correlation(request)
        result = store.records(workspace, "glossary", latest=True, limit=200)
        examples = store.records(workspace, "examples", latest=True, limit=200)
        return {"workspace_id": workspace, "untrusted_content": True, "entries": [
            {"id": row["id"], "version": row["version"], **records.scrub(row["data"])}
            for row in result if row["data"].get("status") != "inactive"
            and (not row["data"].get("object_name") or row["data"]["object_name"] in allowed)
        ], "examples": [
            # Only examples whose every table is visible to the caller; execution still re-checks policy.
            {"id": row["id"], "question": row["data"]["question"], "sql": row["data"]["sql"],
             "tables": row["data"].get("tables", [])}
            for row in examples if row["data"].get("status") != "inactive"
            and row["data"].get("tables") and all(table in allowed for table in row["data"]["tables"])
        ]}

    def mcp_context():
        context = server.request_context
        request = context.request
        return request, context.session, request.scope["synapseiq"]

    @server.list_tools()
    async def mcp_list():
        request, session, (workspace, who, cid, _) = mcp_context()
        try:
            result = await run_in_threadpool(list_tools, request, workspace, who)
        except PolicyError as exc:
            from mcp.shared.exceptions import McpError
            raise McpError(types.ErrorData(code=-32000, message=exc.message, data=exc.payload(cid))) from exc
        key = request.headers.get("Mcp-Session-Id")
        if key:
            stream_sessions[key] = (session, replace(who, assertion=""), result["revision"])
        return [types.Tool(name=item["name"], description=item["description"], inputSchema=item["inputSchema"],
                           _meta={key: item[key] for key in ("dataset_id", "model_id", "model_version", "source", "untrusted_catalog_description",
                                                             "row_grain", "source_dataset_ids", "reviewed_view", "column_values") if key in item})
                for item in result["tools"]]

    @server.call_tool(validate_input=False)
    async def mcp_call(name, arguments):
        _, _, (workspace, who, cid, request_key) = mcp_context()
        failed = False
        try:
            payload = await run_in_threadpool(tools.execute, workspace, who, identifier(name), arguments, cid, request_key)
        except PolicyError as exc:
            payload, failed = exc.payload(cid), True
        return types.CallToolResult(content=[types.TextContent(type="text", text=canonical(payload))],
                                    structuredContent=payload, isError=failed)

    class MCPTransport:
        async def __call__(self, scope, receive, send):
            request = Request(scope, receive)
            cid = str(uuid.uuid4())
            try:
                cid = correlation(request)
                workspace, who = await run_in_threadpool(workspace_access, request,
                                                         request.headers.get("X-Workspace-ID", ""), *WORKSPACE_ROLES)
                request_key = identifier(request.headers.get("Idempotency-Key", cid))
                session_id = request.headers.get("Mcp-Session-Id")
                if session_id:
                    owner = sessions.get(session_id)
                    require(owner and owner[:2] == (who.actor, workspace), 404, "session_not_found", "Session unavailable.")
                    sessions[session_id] = (*owner[:2], now())
                else:
                    require(len(sessions) < 2000, 503, "session_limit", "MCP session capacity is temporarily reached.")
                    limits = discovery_limits(profile, who.access(workspace).roles)
                    await run_in_threadpool(store.rate_limit, workspace, who.actor, "mcp/session",
                                            *limits, "discovery")
                if request.method == "GET":
                    require(session_id, 400, "session_required", "Initialize an MCP session first.")
                scope["synapseiq"] = workspace, who, cid, request_key
                async def mark(message):
                    if message["type"] == "http.response.start":
                        for name, value in message.get("headers", []):
                            if name.lower() == b"mcp-session-id":
                                sessions[value.decode()] = (who.actor, workspace, now())
                        if request.method == "DELETE" and 200 <= message["status"] < 300:
                            sessions.pop(session_id, None)
                            stream_sessions.pop(session_id, None)
                    await send(message)
                await manager.handle_request(scope, receive, mark)
            except PolicyError as exc:
                await JSONResponse(exc.payload(cid), status_code=exc.status)(scope, receive, send)

    app.router.routes.append(Route("/mcp", MCPTransport(), methods=["GET", "POST", "DELETE"]))
    return app


app = create_app()
