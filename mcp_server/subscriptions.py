"""Scheduled reports and threshold alerts over governed, read-only tools.

A subscription stores one executed read (tool + arguments) owned by a user. Every run executes it
as that owner: the owner's *current* configured roles, dataset allowlist, row scope and PII policy
apply, and a revoked grant suspends the report. Runs are triggered by an automation identity
(Curator scheduler) but never execute with that identity's access.
"""
import math
import uuid

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.auth import PolicyError, identifier, require
from backend.records import scrub
from storage.store import canonical, now

KIND = "subscriptions"
INTERVALS = {"hourly": 3600, "daily": 86400, "weekly": 7 * 86400}
COMPARISONS = {"gte": lambda a, b: a >= b, "lte": lambda a, b: a <= b,
               "gt": lambda a, b: a > b, "lt": lambda a, b: a < b}
READ_ACTIONS = {"query", "sql"}
MAX_PER_OWNER = 20
MAX_DUE_PER_RUN = 50


class Alert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_]+$")
    op: str = Field(pattern="^(gte|lte|gt|lt)$")
    threshold: float = Field(ge=-1e12, le=1e12)


class Create(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=500)
    tool: str = Field(min_length=1, max_length=128)
    arguments: dict = Field(default_factory=dict)
    frequency: str = Field(pattern="^(hourly|daily|weekly)$")
    alert: Alert | None = None


def evaluate(rows, alert):
    """Return (triggered, observed): the first row whose alert column crosses the threshold."""
    if not alert:
        return False, None
    compare = COMPARISONS[alert["op"]]
    observed = None
    for row in rows or []:
        value = row.get(alert["column"]) if isinstance(row, dict) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            continue
        observed = value if observed is None else observed
        if compare(value, alert["threshold"]):
            return True, value
    return False, observed


class Subscriptions:
    def __init__(self, store, tools, auth):
        self.store, self.tools, self.auth = store, tools, auth

    def _read_tool(self, workspace, principal, name):
        catalog = self.tools.manifest(workspace, principal)[0]
        require(name in catalog, 403, "forbidden", "Tool is outside this identity's access.")
        require(catalog[name][2] in READ_ACTIONS, 422, "subscription_requires_read",
                "Only governed read queries can be scheduled.")

    def _run(self, workspace, owner, data, correlation, request_key):
        """Execute as the owner. Policy refusals become a recorded run, never an escalation."""
        ran_at = now()
        try:
            principal = self.auth.principal_for(owner)
            principal.access(workspace)
            self._read_tool(workspace, principal, data["tool"])
            result = self.tools.execute(workspace, principal, data["tool"], data["arguments"], correlation, request_key)
        except PolicyError as exc:
            status = "suspended" if exc.status in (401, 403) else "error"
            return {"ran_at": ran_at, "status": status, "error_code": exc.code, "correlation_id": correlation}, None
        rows = result.get("rows") or []
        triggered, observed = evaluate(rows, data.get("alert"))
        return {"ran_at": ran_at, "status": "ok", "row_count": len(rows), "triggered": triggered,
                "observed": observed, "source_run_id": result.get("source_run_id"),
                "freshness": result.get("freshness"), "correlation_id": correlation,
                "preview": scrub(rows[:5])}, result

    @staticmethod
    def _advance(data, run):
        data = {**data, "last_run": run, "next_run_at": run["ran_at"] + INTERVALS[data["frequency"]]}
        if run.get("triggered"):
            data["alerts"] = ([{"ran_at": run["ran_at"], "observed": run["observed"]}] + data.get("alerts", []))[:10]
        if run["status"] == "suspended":
            data["status"] = "suspended"
        return data

    def create(self, workspace, principal, body, correlation):
        require(principal.user, 403, "forbidden", "Scheduled reports belong to signed-in users.")
        try:
            request = Create.model_validate(body)
        except ValidationError as exc:
            raise PolicyError(422, "invalid_subscription", "Subscription does not match its schema.") from exc
        identifier(request.tool)
        require(len(canonical(request.arguments)) <= 16_000, 422, "invalid_subscription", "Arguments are too large.")
        self._read_tool(workspace, principal, request.tool)
        owned = [row for row in self.store.records(workspace, KIND, actor=principal.actor, latest=True, limit=200)
                 if row["data"]["status"] != "deleted"]
        require(len(owned) < MAX_PER_OWNER, 429, "subscription_limit", "Remove a scheduled report before adding another.")
        subscription_id = str(uuid.uuid4())
        data = {"owner": principal.actor, "question": request.question, "tool": request.tool,
                "arguments": request.arguments, "frequency": request.frequency,
                "alert": request.alert.model_dump() if request.alert else None, "status": "active",
                "created_at": now(), "alerts": []}
        # The first run happens now, as the caller, so a report that can't run is refused up front.
        result = self.tools.execute(workspace, principal, request.tool, request.arguments, correlation,
                                    identifier(f"sub-{subscription_id}-0"))
        rows = result.get("rows") or []
        triggered, observed = evaluate(rows, data["alert"])
        data = self._advance(data, {"ran_at": now(), "status": "ok", "row_count": len(rows), "triggered": triggered,
                                    "observed": observed, "source_run_id": result.get("source_run_id"),
                                    "freshness": result.get("freshness"), "correlation_id": correlation,
                                    "preview": scrub(rows[:5])})
        with self.store.transaction(workspace) as conn:
            saved = self.store.put(conn, workspace, KIND, subscription_id, principal.actor, correlation, data)
        return self.view(saved)

    def list(self, workspace, principal):
        rows = self.store.records(workspace, KIND, actor=principal.actor, latest=True, limit=200)
        return {"subscriptions": [self.view(row) for row in rows if row["data"]["status"] != "deleted"]}

    def delete(self, workspace, principal, subscription_id, correlation):
        identifier(subscription_id)
        with self.store.transaction(workspace) as conn:
            row = self.store.record(conn, workspace, KIND, subscription_id)
            require(row and row["data"]["owner"] == principal.actor and row["data"]["status"] != "deleted",
                    404, "not_found", "Scheduled report not found.")
            saved = self.store.put(conn, workspace, KIND, subscription_id, principal.actor, correlation,
                                   {**row["data"], "status": "deleted"}, row["version"])
        return self.view(saved)

    def run_due(self, workspace, principal, correlation, force=False):
        """Run every due report as its owner. Called by the Curator scheduler (curator role)."""
        require(not principal.user and "curator" in principal.access(workspace).roles, 403, "forbidden",
                "Only the scheduling automation can run due reports.")
        due = [row for row in self.store.records(workspace, KIND, latest=True, limit=1000)
               if row["data"]["status"] == "active" and (force or row["data"]["next_run_at"] <= now())]
        summary = {"ran": 0, "triggered": 0, "suspended": 0, "errors": 0}
        for row in due[:MAX_DUE_PER_RUN]:
            data = row["data"]
            slot = str(data["next_run_at"])
            run, _ = self._run(workspace, data["owner"], data, correlation, identifier(f"sub-{row['id']}-{slot}"))
            with self.store.transaction(workspace) as conn:
                current = self.store.record(conn, workspace, KIND, row["id"])
                if current["version"] != row["version"]:
                    continue  # Deleted or updated concurrently; the next tick re-reads it.
                self.store.put(conn, workspace, KIND, row["id"], data["owner"], correlation,
                               self._advance(data, run), row["version"])
            summary["ran"] += 1
            summary["triggered"] += bool(run.get("triggered"))
            summary["suspended"] += run["status"] == "suspended"
            summary["errors"] += run["status"] == "error"
        return {"workspace_id": workspace, "due": len(due), **summary}

    @staticmethod
    def view(row):
        data = row["data"]
        return {"id": row["id"], "version": row["version"], **{key: data.get(key) for key in (
            "question", "tool", "arguments", "frequency", "alert", "status", "created_at", "next_run_at",
            "last_run", "alerts")}}
