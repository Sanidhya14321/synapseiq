import re
from urllib.parse import urlparse

import httpx

from agent.contracts import ServiceError


class ServiceNow:
    """Read the authoritative assignment and decision before asking for execution."""

    def __init__(self, client: httpx.AsyncClient, instance: str, token: str, table: str):
        parts = urlparse(instance)
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password or
                parts.port or parts.path not in {"", "/"} or parts.query or parts.fragment):
            raise ValueError("Use an HTTPS ServiceNow instance origin.")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", table):
            raise ValueError("Invalid ServiceNow table.")
        self.url = f"{instance.rstrip('/')}/api/now/table/{table}"
        self.token = token
        self.client = client

    async def decision(self, sys_id: str, actor_id: str):
        if not re.fullmatch(r"[a-f0-9]{32}", sys_id):
            raise ServiceError("invalid_approval_id")
        try:
            response = await self.client.get(f"{self.url}/{sys_id}", params={
                "sysparm_fields": "sys_id,u_workspace_id,u_approval_id,u_approver_oid,state,u_correlation_id",
                "sysparm_display_value": "false",
            }, headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json"})
            response.raise_for_status()
            record = response.json()["result"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise ServiceError("servicenow_unavailable", retryable=True) from exc
        if record.get("sys_id") != sys_id or record.get("u_approver_oid") != actor_id:
            raise ServiceError("forbidden")
        state = record.get("state")
        if state not in {"approved", "rejected"}:
            raise ServiceError("approval_unavailable")
        workspace, approval, correlation = (record.get(field) for field in (
            "u_workspace_id", "u_approval_id", "u_correlation_id"))
        if not all(isinstance(value, str) and value for value in (workspace, approval, correlation)):
            raise ServiceError("invalid_approval_id")
        return workspace, approval, state == "approved", correlation
