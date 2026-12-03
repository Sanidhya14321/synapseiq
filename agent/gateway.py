import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True)
class Actor:
    id: str
    token: str = field(repr=False)
    workspace_id: str = ""
    route_id: str = ""


def transport_error(exc, operation: str) -> ServiceError:
    if isinstance(exc, BaseExceptionGroup):
        for item in exc.exceptions:
            classified = transport_error(item, operation)
            if classified.status == 429:
                return classified
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
        return ServiceError(429, "rate_limited", "The governed service is rate limited. Try again shortly.")
    return ServiceError(503, "mcp_unavailable", f"Tool {operation} is temporarily unavailable.")


def headers(token: str, correlation_id: str | None = None, idempotency_key: str | None = None) -> dict[str, str]:
    result = {"Authorization": f"Bearer {token}"}
    if correlation_id:
        result["X-Correlation-ID"] = correlation_id
    if idempotency_key:
        result["Idempotency-Key"] = idempotency_key
    return result


class Gateway:
    def __init__(self, client: httpx.AsyncClient, backend_url: str, curator_url: str | None):
        self.client = client
        self.backend_url = backend_url
        self.curator_url = curator_url

    async def request(self, method: str, url: str, token: str, *, correlation_id: str | None = None, **kwargs) -> dict:
        try:
            response = await self.client.request(method, url, headers=headers(token, correlation_id), **kwargs)
            body = response.json() if response.content else {}
        except (httpx.HTTPError, ValueError) as exc:
            raise ServiceError(503, "service_unavailable", "The requested service is unavailable.") from exc
        if not response.is_success:
            error = body.get("error", {}) if isinstance(body, dict) else {}
            raise ServiceError(
                response.status_code, error.get("code", "service_rejected"),
                error.get("message", "The requested service rejected the action."),
                error.get("details"),
            )
        if not isinstance(body, dict):
            raise ServiceError(502, "invalid_service_response", "The service returned an unexpected response.")
        return body

    async def workspaces(self, token: str) -> dict:
        return await self.request("GET", f"{self.backend_url}/v1/workspaces", token)

    async def actor(self, token: str, workspace: str) -> Actor:
        response = await self.workspaces(token)
        for entry in response.get("workspaces", []):
            if workspace in (entry["id"], entry["route_id"]):
                return Actor(response["actor"], token, entry["id"], entry["route_id"])
        raise ServiceError(404, "workspace_unavailable", "This workspace is unavailable to your account.")

    def route(self, actor: Actor, path: str) -> str:
        return f"{self.backend_url}/v1/workspaces/{quote(actor.route_id, safe='')}/{path}"

    @asynccontextmanager
    async def mcp(self, actor: Actor, correlation_id: str, idempotency_key: str | None, message_handler=None):
        request_headers = headers(actor.token, correlation_id, idempotency_key)
        request_headers["X-Workspace-ID"] = actor.route_id
        async with (
            httpx.AsyncClient(headers=request_headers, timeout=httpx.Timeout(75, connect=5), trust_env=False) as http,
            streamable_http_client(f"{self.backend_url}/mcp", http_client=http) as streams,
            ClientSession(*streams[:2], message_handler=message_handler) as session,
        ):
            await session.initialize()
            yield session

    async def discover(self, actor: Actor, correlation_id: str) -> list[dict]:
        try:
            async with self.mcp(actor, correlation_id, None) as session:
                tools = []
                cursor = None
                while True:
                    page = await session.list_tools(cursor=cursor)
                    tools.extend(tool.model_dump(mode="json", exclude_none=True) for tool in page.tools)
                    cursor = page.nextCursor
                    if not cursor:
                        return tools
        except Exception as exc:
            raise transport_error(exc, "discovery") from exc

    async def watch_tools(self, actor: Actor, changed: asyncio.Event):
        async def receive(message):
            if isinstance(message, types.ServerNotification) and isinstance(message.root, types.ToolListChangedNotification):
                changed.set()

        async with self.mcp(actor, "catalog-watch", None, receive) as session:
            await session.list_tools()
            # A long-lived Streamable HTTP session receives catalog invalidation.
            await asyncio.Future()

    async def execute(
        self, actor: Actor, name: str, arguments: dict, correlation_id: str, execution_id: str,
    ) -> dict:
        try:
            async with self.mcp(actor, correlation_id, execution_id) as session:
                result = await session.call_tool(name, arguments=arguments)
                body = result.structuredContent
                if body is None:
                    content = [block.text for block in result.content if block.type == "text"]
                    if len(content) == 1:
                        body = json.loads(content[0])
        except Exception as exc:
            raise transport_error(exc, "execution") from exc
        if not isinstance(body, dict):
            raise ServiceError(502, "invalid_tool_result", "The tool returned an unexpected response.")
        error = body.get("error")
        if isinstance(error, dict):
            code = error.get("code", "tool_error")
            status = 409 if code == "approval_required" else 403 if code in {
                "forbidden", "access_denied", "unauthorized", "pii_blocked", "policy_denied",
                "restricted_column", "row_scope", "query_rejected", "pii", "pii_column",
            } else 429 if code in {"rate_limited", "rate_limit"} else 503 if code in {"source_unavailable", "timeout"} else 422
            raise ServiceError(status, code, error.get("message", "Tool execution was stopped by policy."), error.get("details"))
        if result.isError:
            raise ServiceError(422, "tool_error", "The tool rejected the request.")
        return body

    async def approval(self, actor: Actor, approval_id: str, correlation_id: str, decision: str | None = None) -> dict:
        url = self.route(actor, f"approvals/{quote(approval_id, safe='')}")
        kwargs = {"json": {"decision": decision}} if decision else {}
        return await self.request("POST" if decision else "GET", url, actor.token, correlation_id=correlation_id, **kwargs)

    async def record(self, actor: Actor, kind: str, record_id: str, data: dict, correlation_id: str, **metadata: Any) -> dict:
        return await self.request(
            "POST", self.route(actor, f"records/{kind}"), actor.token,
            correlation_id=correlation_id, json={"id": record_id, "data": data, **metadata},
        )

    async def glossary(self, actor: Actor, correlation_id: str) -> dict:
        return await self.request("GET", self.route(actor, "glossary"), actor.token, correlation_id=correlation_id)

    async def events(self, actor: Actor, after: int) -> dict:
        return await self.request("GET", self.route(actor, "events"), actor.token, params={"after": after, "limit": 50})

    async def curate(self, actor: Actor, method: str, path: str, body: dict | None = None) -> dict:
        if not self.curator_url:
            raise ServiceError(503, "curator_unconfigured", "The Curator service is not configured.")
        args = (
            {"json": {"workspace_id": actor.workspace_id, **body}}
            if body is not None else {"params": {"workspace_id": actor.workspace_id}}
        )
        return await self.request(
            method, f"{self.curator_url}/v1/{path}", actor.token,
            correlation_id=body.get("correlation_id") if body else None, **args,
        )
