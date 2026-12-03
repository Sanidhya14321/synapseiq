"""Durable operation queue for long-running Azure Curator and evaluation requests."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx

from curator.clients import RemoteFailure
from curator.service import Curator, stable

log = logging.getLogger(__name__)
RETRYABLE_CONFLICTS = {"workspace_publication_in_progress", "record_conflict", "conflict"}


def enqueue(curator: Curator, workspace: str, kind: str, identity: str, actor: str,
            correlation: str, **details) -> dict:
    operation_id = stable(workspace, "queued", kind, identity)
    submission = {"workspace_id": workspace, "kind": kind, "actor": actor,
                  "correlation_id": correlation, **details}
    previous = curator.clients.get(workspace, "automations", operation_id, correlation)
    if previous:
        old = previous["data"]
        if "submission" not in old or old["submission"] != submission:
            raise RemoteFailure(409, "operation_id_conflict")
        if old["status"] != "failed":
            return previous
        if old.get("error", {}).get("status", 500) < 500:
            return previous
    return curator.clients.save(workspace, "automations", operation_id,
                                {"status": "busy", "submission": submission, "attempts": 0},
                                correlation, previous["version"] if previous else None)


def process_workspace(curator: Curator, workspace: str) -> None:
    pending = curator.clients.records(workspace, "automations", "curator-worker", status="busy", limit=100)
    for record in pending:
        data = record["data"]
        now = int(datetime.now(timezone.utc).timestamp())
        if "submission" not in data or data.get("lease_until", 0) > now:
            continue
        submission = data["submission"]
        operation_id = record["id"]
        correlation = submission["correlation_id"]
        update = {**data, "lease_until": now + 1800, "attempts": data["attempts"] + 1}
        try:
            claim = curator.clients.save(workspace, "automations", operation_id, update,
                                         correlation, record["version"])
        except RemoteFailure as error:
            if error.status == 409:
                continue
            raise
        try:
            if submission["kind"] == "run":
                result = curator.run(workspace, submission["run_id"], submission["actor"], correlation)
            else:
                result = curator.decide(workspace, submission["proposal_id"], submission["decision_id"],
                                        submission["action"], submission["actor"], correlation)
            terminal = {**update, "status": "completed", "result": result}
        except (RemoteFailure, httpx.TransportError, ValueError, KeyError, OSError) as error:
            status = error.status if isinstance(error, RemoteFailure) else 503
            code = error.code if isinstance(error, RemoteFailure) else type(error).__name__
            retryable = status >= 500 or status == 429 or code in RETRYABLE_CONFLICTS
            retry = retryable and update["attempts"] < 5
            terminal = {**update, "status": "busy" if retry else "failed",
                        "error": {"code": code, "status": status}}
            terminal["lease_until"] = now + min(60, 2 ** update["attempts"]) if retry else 0
            log.warning("curator operation incomplete workspace=%s correlation_id=%s operation_id=%s code=%s",
                        workspace, correlation, operation_id, code)
        curator.clients.save(workspace, "automations", operation_id, terminal,
                             correlation, claim["version"])
