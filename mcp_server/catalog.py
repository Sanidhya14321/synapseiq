"""Authoritative catalog snapshots and actor-specific visibility."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import re

from backend.auth import require
from mcp_server.relationships import governed_views, reviewed_views
from storage.store import digest, now


COLUMN_TYPES = frozenset({"integer", "number", "boolean", "date", "datetime", "string"})
SENSITIVE_NAME = re.compile(r"(e_?mail|phone|ssn|password|secret|token|birth|address|mobile|passport|aadhaar)", re.I)


# Adapters whose reviewed views are governed definitions served by this backend (fixture, PostgreSQL).
LOCAL_MODES = ("fixture", "database")


def sql_name(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", value)


def export(dataset):
    return {**dataset, "columns": [dict(column) for column in dataset["columns"] if not column["pii"]]}


def dataset_access(grant, key, dataset, config):
    if grant.datasets is not None and not {key, dataset["dataset_id"]}.intersection(grant.datasets):
        return False
    scope = dataset.get("row_scope_column") or config.get("row_scope_columns", {}).get(key)
    if grant.row_scopes:
        if key in config.get("deny_scoped", []) or scope and scope not in grant.row_scopes:
            return False
        if not scope and key not in config.get("public_datasets", ()):
            return False
    return True


from mcp_server.release import check_release


class Catalog:
    def __init__(self, store, adapter, config, max_age):
        self.store, self.adapter, self.config, self.max_age = store, adapter, config, max_age

    def refresh(self, workspace, event=None, actor="catalog-poller"):
        config = self.config[workspace]
        with self.store.transaction(workspace, "catalog") as conn:
            old = self.store.snapshot(workspace, conn)
            previous = old["data"] if old else {"datasets": {}, "models": {}}
            if event:
                saved = self.store.record(conn, workspace, "catalog_events", event["event_id"])
                if saved:
                    normalized = {key: value for key, value in event.items() if key != "occurred_at"}
                    stored = {key: value for key, value in saved["data"]["event"].items() if key != "occurred_at"}
                    require(stored == normalized, 409, "event_conflict", "Event ID has already been used.")
                    return {"workspace_id": workspace, "revision": old["revision"], "duplicate": True}
            if event and self.adapter.mode in LOCAL_MODES and (event["event_type"].startswith("fixture.")
                                or event["event_type"].startswith(("dataset.", "dataset_"))):
                if event["event_type"] in ("fixture.view_published", "fixture.view_removed"):
                    check_release(self.store, conn, workspace, config, event)
                self.adapter.apply_fixture_event(workspace, conn, event, actor, config, previous)
            source = self.adapter.discover(workspace, conn=conn)
            current = {"datasets": {}, "models": {}}
            for candidate in source["datasets"]:
                schema, name = candidate["schema"], candidate["name"]
                if ((schema not in config["allowed_schemas"] and f"{schema}.{name}" not in config.get("extra_tables", ()))
                        or not sql_name(schema) or not sql_name(name)):
                    continue
                key = f"{schema}.{name}"
                if key in config.get("denied_objects", []):
                    continue
                pii = {item.lower() for item in config.get("pii", {}).get(key, [])}
                approved = config.get("approved_columns", {}).get(key)
                columns = []
                for col in candidate["columns"]:
                    if not sql_name(col["name"]) or col["type"] not in COLUMN_TYPES:
                        continue
                    private = (bool(col.get("pii")) or col["name"].lower() in pii or bool(SENSITIVE_NAME.search(col["name"]))
                               or (approved is not None and col["name"] not in approved)
                               or (approved is None and self.adapter.mode == "azure"
                                   and schema not in config.get("classified_public_schemas", [])))
                    entry = {"name": col["name"], "type": col["type"], "pii": private,
                             "description": str(col.get("description") or "")[:1000]}
                    values = col.get("values")
                    # Profiled values are kept only for readable, low-cardinality text columns.
                    if (not private and col["type"] == "string" and isinstance(values, list) and 0 < len(values) <= 25
                            and all(isinstance(value, str) and 0 < len(value) <= 100 for value in values)):
                        entry["values"] = sorted(set(values))
                    columns.append(entry)
                if not any(not col["pii"] for col in columns):
                    continue
                stable = f"{workspace}/datasets/{config['database']}/{schema}/{name}" if workspace.startswith("/") else key
                current["datasets"][key] = {
                    "id": key, "dataset_id": stable, "schema": schema, "name": name,
                    "description": str(candidate.get("description") or "")[:1000],
                    "columns": columns, "modified_at": candidate.get("modified_at"),
                    "row_scope_column": candidate.get("row_scope_column") or config.get("row_scope_columns", {}).get(key)
                                        or ("region" if schema == "copilot_outputs" else None),
                }
                if self.adapter.mode in LOCAL_MODES and candidate.get("definition"):
                    definition = candidate["definition"]
                    current["datasets"][key]["reviewed_view"] = {
                        "source": definition["source"], "group_by": definition["group_by"],
                        "metrics": {alias: item[1] for alias, item in definition["metrics"].items()},
                    }
            for candidate in source["models"]:
                key, fields, outputs = candidate.get("id"), candidate.get("features"), candidate.get("score_columns")
                if (not isinstance(key, str) or not sql_name(candidate.get("name")) or not isinstance(fields, dict)
                    or not fields or len(fields) > 64 or not isinstance(outputs, list) or not outputs
                    or not all(sql_name(name) and typ in COLUMN_TYPES and not SENSITIVE_NAME.search(name)
                               for name, typ in fields.items())
                    or not all(sql_name(name) and not SENSITIVE_NAME.search(name) for name in outputs)):
                    continue
                current["models"][key] = {field: candidate[field] for field in (
                    "id", "name", "version", "description", "features", "score_columns", "batch_operation",
                    "drift_operation", "trained_at") if field in candidate}
            for kind, entries in current.items():
                for key, entry in entries.items():
                    before = previous[kind].get(key, {})
                    lineage = before.get("lineage", {})
                    if event and event.get("object_id") in {key, entry.get("dataset_id")} and event["event_type"] not in (
                        "dataset_removed", "dataset.removed", "model_removed", "refresh"
                    ):
                        observed = event.get("occurred_at") or now()
                        if observed >= lineage.get("observed_at", 0):
                            lineage = {"source_run_id": event["source_run_id"], "correlation_id": event["correlation_id"],
                                       "observed_at": observed, "event_id": event["event_id"],
                                       "actor": event.get("source_actor") or actor, "notifier_actor": actor,
                                       "upstream": event.get("lineage", [])}
                            if "reviewed_view" in event:
                                entry["reviewed_view"] = event["reviewed_view"]
                    if self.adapter.mode not in LOCAL_MODES and before.get("reviewed_view") and "reviewed_view" not in entry:
                        entry["reviewed_view"] = before["reviewed_view"]
                    entry["lineage"] = lineage

            for entry in current["datasets"].values():
                view = entry.get("reviewed_view")
                if view and not entry["row_scope_column"]:
                    upstream = current["datasets"].get(view["source"])
                    scope = upstream and upstream["row_scope_column"]
                    if scope in view["group_by"]:
                        entry["row_scope_column"] = scope

            changes = []
            for kind, entries in current.items():
                for key in sorted(entries.keys() | previous[kind].keys()):
                    before, after = previous[kind].get(key), entries.get(key)
                    if before != after:
                        change = "added" if before is None else "removed" if after is None else "updated"
                        changes.append({"kind": kind, "object_id": key, "change": change,
                                        "stable_id": (after or before).get("dataset_id", key),
                                        "scope": (after or before).get("row_scope_column")})
            revision = digest(current)
            self.store.set_snapshot(conn, workspace, revision, current)
            if event:
                self.store.put(conn, workspace, "catalog_events", event["event_id"], actor, event["correlation_id"],
                               {"event": event, "applied": True, "revision": revision, "changes": changes})
            elif changes:
                event_id = hashlib.sha256(f"{old and old['revision']}:{revision}:{now()}".encode()).hexdigest()
                self.store.put(conn, workspace, "catalog_events", event_id, actor, event_id,
                               {"applied": True, "revision": revision, "changes": changes})
            return {"workspace_id": workspace, "revision": revision, "changes": changes, "duplicate": False}

    def view(self, workspace, grant):
        snapshot = self.store.snapshot(workspace)
        require(snapshot and now() - snapshot["checked_at"] <= self.max_age, 503, "catalog_stale",
                "A fresh workspace catalog is unavailable.")
        data = snapshot["data"]
        if any(item["schema"] == "copilot_outputs" for item in data["datasets"].values()):
            output_jobs = self.store.records(workspace, "jobs", actor=grant.actor, latest=True, status="succeeded", limit=200)
            owned = {row["data"].get("result", {}).get("object") for row in output_jobs
                     if row["data"].get("execution_scope", {}) == grant.row_scopes}
            data["datasets"] = {key: item for key, item in data["datasets"].items()
                                if item["schema"] != "copilot_outputs" or key in owned}
        datasets = {key: dataset for key, dataset in data["datasets"].items()
                    if dataset_access(grant, key, dataset, self.config[workspace])}
        models = {key: value for key, value in data["models"].items()
                  if grant.models is None or key in grant.models or value["name"] in grant.models}
        semantic = self.store.records(workspace, "semantic", latest=True, limit=10_001)
        require(len(semantic) <= 10_000, 503, "catalog_limit", "Semantic catalog capacity is exceeded.")
        for record in semantic:
            values = record["data"]
            dataset = datasets.get(values["dataset_id"])
            if dataset is None:
                continue
            column = values.get("column")
            if column:
                for item in dataset["columns"]:
                    if item["name"] == column:
                        item["pii"] = item["pii"] or values.get("pii", False)
                        if values.get("status") != "inactive":
                            item["description"] = values["description"]
            elif values.get("status") != "inactive":
                dataset["description"] = values["description"]
        datasets = reviewed_views(governed_views(datasets, grant.row_scopes), grant.row_scopes)
        datasets = {key: value for key, value in datasets.items() if any(not col["pii"] for col in value["columns"])}
        since = datetime.fromtimestamp(snapshot["checked_at"], tz=timezone.utc).isoformat()
        return datasets, models, digest({"datasets": datasets, "models": models}), since


def tool_slugs(entries):
    folded = {key: value["name"].lower() for key, value in entries.items()}
    counts = Counter(folded.values())
    return {
        key: value if counts[value] == 1 and len(value) <= 44 and not re.search(r"_[0-9a-f]{12}$", value)
        else f"{value[:29]}_{hashlib.sha256(key.encode()).hexdigest()[:12]}"
        for key, value in folded.items()
    }
