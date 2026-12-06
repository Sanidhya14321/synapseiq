"""Application persistence access, input validation and telemetry minimization."""
import logging
from datetime import datetime
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from storage.store import canonical

from backend.auth import PolicyError, identifier, require


EMAIL = re.compile(r"[\w.%+-]+@[\w.-]+\.[a-z]{2,}", re.I)
SECRET = re.compile(r"(?i)(?:bearer\s+\S+|(?:api[_ -]?key|password|secret|token)\s*[:=]\s*[^\s,]+|\beyJ[A-Za-z0-9_.-]{20,})")
PHONE = re.compile(r"(?<![\w.])(?:\+?\d[ .()-]*){9,15}(?![\w.])")
# Random UUIDs can contain digit runs joined by "-" that look like phone numbers; never redact them.
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
ISO_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")
RESTRICTED_FIELD = re.compile(r"(password|credential|secret|access_token|authorization|connection_string)", re.I)


def scrub_text(value: str) -> str:
    if ISO_TIMESTAMP.fullmatch(value):
        try:
            datetime.fromisoformat(value)
        except ValueError:
            pass
        else:
            return value
    value = EMAIL.sub("[redacted]", SECRET.sub("[redacted]", value))
    protected = [match.span() for match in UUID.finditer(value)]
    return PHONE.sub(lambda match: match.group(0) if any(start <= match.start() < end for start, end in protected)
                     else "[redacted]", value)


def scrub(value):
    if isinstance(value, str):
        return scrub_text(value[:4000])
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items() if not RESTRICTED_FIELD.search(key)}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


class RecordModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Question(RecordModel):
    question: str = Field(default="", max_length=4000)
    status: str = Field(pattern="^(success|error|empty|retried|clarification|declined|pending|denied|invalid_result|approval_required)$")
    tools_used: list[str] = Field(default_factory=list, max_length=30)
    sql: str | None = Field(default=None, max_length=8000)
    row_count: int | None = Field(default=None, ge=0, le=1000)
    latency_ms: int | None = Field(default=None, ge=0, le=3_600_000)
    retries: int = Field(default=0, ge=0, le=20)
    source_run_id: str | None = None
    dataset_ids: list[str] = Field(default_factory=list, max_length=30)
    share_with_curator: bool = False
    curator_opt_in: bool = False
    purpose: str = Field(default="chat", pattern="^(chat|evaluation)$")
    thread_id: str | None = None
    sources: list[str] = Field(default_factory=list, max_length=30)
    model_id: str | None = Field(default=None, max_length=512)


class Feedback(RecordModel):
    question_id: str
    rating: int = Field(ge=-1, le=1)
    correction: str = Field(default="", max_length=4000)
    share_with_curator: bool | None = None


class Semantic(RecordModel):
    dataset_id: str
    column: str | None = None
    description: str = Field(max_length=2000)
    synonyms: list[str] = Field(default_factory=list, max_length=25)
    pii: bool = False
    source: str = Field(default="curator", pattern="^(curator|human)$")
    source_run_id: str | None = None
    status: str = Field(default="active", pattern="^(active|inactive)$")
    operation_id: str | None = None
    object_name: str | None = None
    column_name: str | None = None


class Glossary(RecordModel):
    term: str = Field(min_length=1, max_length=200)
    definition: str = Field(max_length=2000)
    sql_expression: str = Field(default="", max_length=2000)
    source_run_id: str | None = None
    status: str = Field(default="active", pattern="^(active|inactive)$")
    operation_id: str | None = None
    object_name: str | None = None


class Example(RecordModel):
    """A reviewed question and the read-only SQL that answers it (verified query memory)."""
    question: str = Field(min_length=3, max_length=500)
    sql: str = Field(min_length=8, max_length=4000)
    tables: list[str] = Field(default_factory=list, max_length=20)
    source_run_id: str | None = None
    status: str = Field(default="active", pattern="^(active|inactive)$")
    operation_id: str | None = None


SCHEMAS = {"questions": Question, "feedback": Feedback, "semantic": Semantic, "glossary": Glossary,
           "examples": Example}
METADATA_KINDS = {"semantic", "glossary", "examples"}
VERSIONED = {"proposals", "semantic", "glossary", "examples", "automations"}
CURATOR_RECORDS = {"proposals", "evaluations", "activity", "automations"}


def normalize(kind, data, workspace, actor, record_id, correlation):
    data = dict(data)
    if kind in {"questions", "feedback"}:
        for field, expected in (("workspace_id", workspace), ("actor", actor), ("correlation_id", correlation),
                                ("question_id" if kind == "questions" else "feedback_id", record_id)):
            require(data.pop(field, expected) == expected, 403, "forbidden", "Record identity disagrees with the caller.")
        if kind == "questions":
            for original, target in (("tools", "tools_used"), ("retry_count", "retries")):
                if original in data:
                    data[target] = data.pop(original)
            data.pop("attempts", None)
            if source := data.pop("source", None):
                data["sources"] = [source] if isinstance(source, str) else source
            if dataset := data.pop("dataset_id", None):
                data["dataset_ids"] = [dataset]
        elif data.get("correction") is None:
            data["correction"] = ""
    if kind in METADATA_KINDS:
        for field in ("actor", "workspace_id", "correlation_id"):
            data.pop(field, None)
        if kind == "examples" and isinstance(data.get("sql"), str):
            # Derived server-side: access filtering must not trust a client-supplied table list.
            data["tables"] = sorted(set(re.findall(r"(?i)\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)",
                                                   re.sub(r"'[^']*'", "''", data["sql"]))))
        if kind == "semantic":
            data["dataset_id"] = data.get("dataset_id") or data.get("object_name")
            data["column"] = data.get("column") or data.get("column_name")
    return data


# Identity fields have their own validation. Applying the free-text scrubber
# to them would change retry keys and break links between records.
RECORD_IDS = {
    "source_run_id", "run_id", "question_id", "approval_id", "approved_by", "proposal_id",
    "evaluation_id", "operation_id", "decision_operation", "decision_id", "decided_by",
    "requested_by", "event_id", "publication_event_id", "rollback_event_id", "correlation_id",
    "job_id", "thread_id", "actor",
}
ID_LISTS = {"proposal_ids", "evidence_ids", "question_ids"}
ASSET_FIELDS = {"dataset_id", "model_id"}
ASSET_LISTS = {"dataset_ids", "sources"}
REVISION_FIELDS = {"previous_revision", "published_revision"}
ASSET_ID = re.compile(r"[A-Za-z0-9_.:/-]{1,512}")


def asset_identifier(value):
    require(isinstance(value, str) and ASSET_ID.fullmatch(value), 422, "invalid_id", "Use a valid asset identifier.")
    return value


def record_fields(data, workspace, *, extra_ids=()):
    result = {}
    for key, value in data.items():
        if RESTRICTED_FIELD.search(key):
            continue
        if value is not None and (key in RECORD_IDS or key in extra_ids):
            result[key] = identifier(value)
        elif value is not None and key in REVISION_FIELDS:
            result[key] = value if type(value) is int and value >= 0 else identifier(value)
        elif value is not None and key in ASSET_FIELDS:
            result[key] = asset_identifier(value)
        elif key in ID_LISTS or key in ASSET_LISTS:
            require(isinstance(value, list), 422, "invalid_record", "Expected a list of stable IDs.")
            validate = asset_identifier if key in ASSET_LISTS else identifier
            result[key] = [validate(item) for item in value]
        elif key == "workspace_id":
            require(value == workspace, 403, "forbidden", "Record workspace disagrees with the caller.")
            result[key] = workspace
        else:
            result[key] = scrub(value)
    return result


def curator_record_fields(kind, data, workspace):
    extra_ids = ("operation",) if kind == "automations" else ()
    result = record_fields(data, workspace, extra_ids=extra_ids)
    if kind == "evaluations" and isinstance(data.get("cases"), list):
        result["cases"] = [record_fields(case, workspace, extra_ids=("case_id",))
                           if isinstance(case, dict) else scrub(case) for case in data["cases"]]
    if kind == "automations":
        for key in ("observations", "candidates"):
            if key in data:
                items = data[key]
                require(isinstance(items, list) and all(isinstance(item, dict) for item in items),
                        422, "invalid_record", "Expected a list of Curator snapshot objects.")
                result[key] = [record_fields(item, workspace, extra_ids=("id",)) for item in items]
        for key in ("submission", "result"):
            if isinstance(data.get(key), dict):
                result[key] = record_fields(data[key], workspace, extra_ids=("id",))
        if "notices" in data:
            # Pending notices are replayed as activity records; keep their IDs as validated IDs.
            items = data["notices"]
            require(isinstance(items, list) and all(isinstance(item, dict) and isinstance(item.get("data"), dict)
                                                    for item in items),
                    422, "invalid_record", "Expected a list of Curator notices.")
            result["notices"] = [{"key": identifier(item["key"]), "data": record_fields(item["data"], workspace)}
                                 for item in items]
        raw_result = data.get("result")
        if isinstance(raw_result, dict) and isinstance(raw_result.get("data"), dict):
            result["result"]["data"] = record_fields(raw_result["data"], workspace)
    return result


def curator_payload(kind, data, workspace):
    require(data.get("workspace_id", workspace) == workspace, 403, "forbidden",
            "Record workspace disagrees with the caller.")
    if kind == "proposals":
        proposal_type = data.get("type") or data.get("proposal_type")
        definition = data.get("definition") or data.get("proposal_body")
        require(proposal_type in {"view", "description", "glossary", "example", "materialized_view", "pipeline", "writeback"}
                and isinstance(definition, dict)
                and data.get("status") in {"pending", "approved", "rejected", "deploying", "deployed", "evaluated",
                                           "failed", "rolled_back", "publishing", "evaluating", "published", "rolling_back",
                                           "rollback_evaluating", "rehearsing", "rehearsal_failed",
                                           "ready_for_review", "stale"},
                422, "invalid_record", "Invalid proposal.")
    elif kind == "evaluations":
        total, correct, accuracy = data.get("total", data.get("total_questions")), data.get("correct"), data.get("accuracy")
        require(type(total) is int and type(correct) is int and 0 <= correct <= total <= 10000
                and isinstance(accuracy, (float, int)) and abs(accuracy - (correct / total if total else 0)) < 0.0001,
                422, "invalid_record", "Evaluation totals and accuracy disagree.")
    elif kind == "activity":
        require(isinstance(data.get("type"), str) and (data["type"].startswith("curator.") or data["type"] in {"automation.digest", "automation.anomaly"}),
                422, "invalid_record", "Invalid activity type.")
    else:
        require(data.get("status") in {"busy", "idle", "completed", "running", "failed"},
                422, "invalid_record", "Invalid automation state.")
    return curator_record_fields(kind, data, workspace)


def write(store, workspace, principal, kind, record_id, data, expected_version, correlation):
    identifier(record_id)
    require(kind in SCHEMAS or kind in CURATOR_RECORDS, 404, "unknown_record_kind", "Unknown writable record kind.")
    interaction = kind in {"questions", "feedback"}
    if interaction:
        principal.access(workspace, "reader")
        require(principal.user, 403, "forbidden", "Interaction records require a user identity.")
    else:
        principal.access(workspace, "curator")
    try:
        data = normalize(kind, data, workspace, principal.actor, record_id, correlation)
        require(len(canonical(data)) <= 96_000, 422, "invalid_record", "Record exceeds its size limit.")
        values = (curator_payload(kind, data, workspace) if kind in CURATOR_RECORDS else
                  SCHEMAS[kind].model_validate(data).model_dump(exclude_none=True))
    except (ValidationError, ValueError, RecursionError) as exc:
        logging.getLogger("synapseiq").warning("invalid record kind=%s id=%s reason=%s", kind, record_id,
                                               str(exc).replace("\n", " ")[:300])
        raise PolicyError(422, "invalid_record", "The record does not match its schema.") from exc
    with store.transaction(workspace) as conn:
        previous = store.record(conn, workspace, kind, record_id)
        shared = False
        if interaction:
            require(not previous or previous["actor"] == principal.actor, 404, "record_not_found", "Record unavailable.")
            shared = values.pop("share_with_curator", None)
            if kind == "questions":
                shared = bool(shared or values.get("curator_opt_in")) and values["purpose"] != "evaluation"
                values["curator_opt_in"] = shared
            if kind == "questions":
                values.pop("sql", None)
                values["tools_used"] = [identifier(name) for name in values["tools_used"]]
                if not shared:
                    values.pop("question", None)
            else:
                question = store.record(conn, workspace, "questions", identifier(values["question_id"]))
                require(question and question["actor"] == principal.actor, 404, "record_not_found", "Question unavailable.")
                shared = bool(shared is not False and question["shared"])
                require(values["rating"] or values["correction"], 422, "invalid_record", "Feedback is empty.")
                if not shared:
                    values.pop("correction", None)
            values = record_fields(values, workspace)
        if kind in METADATA_KINDS:
            values = record_fields(values, workspace)
        if kind == "semantic":
            if previous:
                before = previous["data"]
                require(before["dataset_id"] == values["dataset_id"] and before.get("column") == values.get("column"),
                        409, "record_conflict", "Semantic record identity cannot change.")
                if before.get("pii"):
                    values["pii"] = True
            snapshot = store.snapshot(workspace, conn)
            dataset = snapshot and snapshot["data"]["datasets"].get(values["dataset_id"])
            require(dataset and (values.get("column") is None or any(
                column["name"] == values["column"] for column in dataset["columns"])),
                422, "invalid_record", "Semantic record must reference a catalog object or column.")
        if kind == "glossary" and previous:
            require(previous["data"]["term"] == values["term"], 409, "record_conflict", "Glossary term cannot change.")
        require(expected_version is None or kind in VERSIONED,
                422, "invalid_record", "This kind accepts idempotent inserts.")
        result = store.put(conn, workspace, kind, record_id, principal.actor, correlation,
                           values, expected_version, shared)
        if not previous or previous["version"] != result["version"]:
            store.audit(conn, workspace, principal.actor, correlation, action="record_write",
                        kind=kind, record_id=record_id, version=result["version"], outcome="ok")
        return result


def read(store, workspace, principal, kind, **pagination):
    grant = principal.access(workspace)
    roles = grant.roles
    if kind in {"questions", "feedback"}:
        require(roles & {"reader", "curator"}, 403, "forbidden", "Interaction record access is required.")
        return store.records(workspace, kind, actor=principal.actor, shared="curator" in roles, **pagination)
    if kind == "jobs":
        principal.access(workspace, "operator", "auditor")
        return store.records(workspace, kind, actor=None if "auditor" in roles else principal.actor,
                             latest=True, **pagination)
    if kind == "activity":
        principal.access(workspace, "reader", "curator", "approver", "auditor")
    elif kind == "automations":
        principal.access(workspace, "curator")
    elif kind == "audit":
        principal.access(workspace, "auditor")
    elif kind in METADATA_KINDS:
        principal.access(workspace, "curator")
    else:
        require(kind in {"proposals", "evaluations"}, 404, "unknown_record_kind", "Unknown record kind.")
        principal.access(workspace, "curator", "approver", "auditor")
    return store.records(workspace, kind, latest=bool(pagination.get("record_id") or pagination.get("status")), **pagination)
