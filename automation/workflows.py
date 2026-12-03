"""Produce workspace-scoped digests and anomaly notices using governed queries."""
from __future__ import annotations

import json
import math
import operator
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from curator.clients import RemoteFailure
from curator.service import Curator, stable
from eval.run_eval import comparable_rows


def run_scheduled(curator: Curator, workspace: str, run_id: str, workflow: str, actor: str, correlation: str):
    clients = curator.clients
    key = stable(workspace, workflow, run_id)
    prior = clients.get(workspace, "automations", key, correlation)
    if prior:
        result = prior["data"]["result"]
        if (result["actor"], result["correlation_id"]) != (actor, correlation):
            raise RemoteFailure(409, "schedule_run_id_conflict")
        if prior["data"]["status"] == "completed":
            return result
    else:
        base = {"workspace_id": workspace, "actor": actor, "source_run_id": run_id,
                "correlation_id": correlation}
        if workflow == "digest":
            summary = digest(curator, workspace, correlation, base)
            notices = [{"key": key, "data": summary}]
        else:
            summary = anomalies(curator, workspace, correlation, base)
            notices = [{"key": key + ":" + row["rule_id"],
                        "data": {"type": "automation.anomaly", **base}}
                       for row in summary["observations"] if row["triggered"]]
        prior = clients.save(workspace, "automations", key, {
            "status": "running", "result": summary, "notices": notices,
        }, correlation)
    pending = prior["data"]
    for notice in pending["notices"]:
        curator.notice(workspace, correlation, notice["key"], notice["data"])
    clients.save(workspace, "automations", key, {"status": "completed", "result": pending["result"]},
                 correlation, prior["version"])
    return pending["result"]


def digest(curator: Curator, workspace: str, correlation: str, base: dict) -> dict:
    clients = curator.clients
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    after = 0
    event_count = 0
    while True:
        page = clients.backend_request("GET", workspace, "events", correlation,
                                       params={"since": since, "after": after})
        event_count += len(page["events"])
        next_after = page.get("next_after")
        if not next_after or after == next_after:
            break
        after = next_after
    proposals = clients.records(workspace, "proposals", correlation, since=since, limit=100)
    latest = {}
    for version in proposals:
        latest[version["id"]] = version
    evaluation = clients.records(workspace, "evaluations", correlation, since=since, limit=100)
    return {"type": "automation.digest", **base, "catalog_events": event_count,
            "proposal_statuses": dict(Counter(item["data"]["status"] for item in latest.values())),
            "latest_accuracy": evaluation[-1]["data"]["accuracy"] if evaluation else None}


def anomalies(curator: Curator, workspace: str, correlation: str, base: dict) -> dict:
    clients = curator.clients
    configured = os.getenv("AUTOMATION_RULES_FILE")
    rules = (json.loads(Path(configured).read_text()).get(workspace, []) if configured
             else [{"id": "fixture-return-rate", "tool": "query_order_facts",
                    "arguments": {"metrics": [{"op": "avg", "column": "returned_flag", "alias": "rate"}]},
                    "field": "rate", "threshold": 0.35, "comparison": "gte"}] if clients.local else [])
    comparisons = {"gte": operator.ge, "lte": operator.le}
    if not rules:
        raise RemoteFailure(409, "no_anomaly_rules_for_workspace")
    observations = []
    reader_file = os.getenv("AUTOMATION_READER_TOKEN_FILE")
    reader_token = Path(reader_file).read_text().strip() if reader_file else None
    for rule in rules:
        if not rule["tool"].startswith("query_"):
            raise RemoteFailure(422, "anomaly_rule_requires_typed_read")
        result = clients.backend_request("POST", workspace, f"tools/{rule['tool']}", correlation,
                                         token=reader_token, json={"arguments": rule["arguments"]})
        rows = comparable_rows(result)
        value = rows[0].get(rule["field"]) if rows and isinstance(rows[0], dict) else None
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise RemoteFailure(422, "anomaly_metric_unavailable")
        triggered = comparisons[rule["comparison"]](value, rule["threshold"])
        asset_ids = result.get("dataset_ids", [])
        observations.append({"rule_id": rule["id"], "observed": value, "threshold": rule["threshold"],
                             "triggered": triggered, "tool": rule["tool"],
                             "dataset_id": rule.get("dataset_id") or (asset_ids[0] if asset_ids else None)})
    return {"type": "automation.anomaly_run", **base, "observations": observations}
