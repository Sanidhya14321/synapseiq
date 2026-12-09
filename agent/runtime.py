import asyncio
import hashlib
import json
import logging
import os
import time
from uuid import uuid4
from contextlib import asynccontextmanager

import aiosqlite
import httpx
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from agent.config import Settings
from agent.gateway import Actor, Gateway, ServiceError
from agent.graph import Context, compile_graph, stable_id
from agent.planner import AzurePlanner, choose_tools, make_planner
from agent.sql_explain import explain_result
from agent.synapse_connector import TRACE

logger = logging.getLogger("synapseiq.chat")


class Experience:
    def __init__(self, gateway: Gateway, planner, graph, journal: aiosqlite.Connection):
        self.gateway, self.planner, self.graph, self.journal = gateway, planner, graph, journal
        self._recommended: dict[str, tuple[float, list[dict]]] = {}
        # Bounded lock striping protects in-process graph replay and thread ordering.
        self.locks = [asyncio.Lock() for _ in range(128)]

    async def initialize(self):
        await self.journal.execute("PRAGMA journal_mode=WAL")
        await self.journal.execute("""
            CREATE TABLE IF NOT EXISTS conversation_turn (
                conversation TEXT NOT NULL,
                question_id TEXT NOT NULL PRIMARY KEY,
                input TEXT NOT NULL,
                started REAL NOT NULL,
                response TEXT,
                status TEXT NOT NULL,
                approval_id TEXT,
                telemetry_pending INTEGER NOT NULL DEFAULT 0
            )
        """)
        async with self.journal.execute("PRAGMA table_info(conversation_turn)") as cursor:
            columns = {row["name"] for row in await cursor.fetchall()}
        if "telemetry_pending" not in columns:
            await self.journal.execute("ALTER TABLE conversation_turn ADD COLUMN telemetry_pending INTEGER NOT NULL DEFAULT 0")
        await self.journal.execute("""
            CREATE TABLE IF NOT EXISTS conversation_index (
                conversation TEXT NOT NULL PRIMARY KEY,
                owner TEXT NOT NULL,
                workspace TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                title TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL,
                turns INTEGER NOT NULL DEFAULT 0,
                pinned INTEGER NOT NULL DEFAULT 0
            )
        """)
        await self.journal.execute("CREATE INDEX IF NOT EXISTS conversation_index_owner ON conversation_index(owner, workspace, updated)")
        await self.journal.execute("CREATE INDEX IF NOT EXISTS conversation_turn_lookup ON conversation_turn(conversation, started)")
        await self.journal.commit()

    @staticmethod
    def conversation(actor: Actor, thread_id: str) -> str:
        return stable_id("conversation", actor.workspace_id, actor.id, thread_id)

    def lock(self, conversation: str):
        return self.locks[hash(conversation) % len(self.locks)]

    async def row(self, query: str, arguments: tuple) -> aiosqlite.Row | None:
        async with self.journal.execute(query, arguments) as cursor:
            return await cursor.fetchone()

    async def history(self, conversation: str, current_id: str) -> list[dict]:
        async with self.journal.execute(
            "SELECT input, response FROM conversation_turn WHERE conversation=? AND question_id!=?"
            " AND response IS NOT NULL ORDER BY started DESC LIMIT 4", (conversation, current_id),
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            {"question": json.loads(row["response"]).get("interpreted") or json.loads(row["input"])["question"],
             "tool": json.loads(row["response"])["tool"],
             "status": json.loads(row["response"])["status"]}
            for row in reversed(rows)
        ]

    async def ask(
        self, actor: Actor, thread_id: str, question: str, request_id: str,
        mode: str = "auto", curator_opt_in: bool = False, correlation_id: str | None = None,
    ) -> dict:
        conversation = self.conversation(actor, thread_id)
        question_id = stable_id(conversation, request_id)
        correlation = correlation_id or question_id
        config = {"configurable": {"thread_id": question_id}}
        request = {"question": question, "mode": mode, "curator_opt_in": curator_opt_in, "correlation_id": correlation}
        async with self.lock(conversation):
            row = await self.row("SELECT * FROM conversation_turn WHERE question_id=?", (question_id,))
            if row and json.loads(row["input"]) != request:
                raise ServiceError(409, "request_conflict", "That request ID has already been used.")
            if row and row["response"]:
                prior = json.loads(row["response"])
                # If a process stopped after graph progress, prefer the persisted graph.
                state = await self.graph.aget_state(config)
                if prior["status"] != "approval_required" or state.interrupts:
                    await self.sync_telemetry(actor, row)
                    return prior
            if not row:
                active = await self.row(
                    "SELECT status, approval_id FROM conversation_turn WHERE conversation=? "
                    "AND status IN ('approval_required','running') ORDER BY started DESC LIMIT 1", (conversation,),
                )
                if active:
                    code = "approval_pending" if active["status"] == "approval_required" else "request_pending"
                    raise ServiceError(409, code, "Resolve or retry the active turn before starting a new one.",
                                       {"approval_id": active["approval_id"]})
                await self.journal.execute(
                    "INSERT INTO conversation_turn (conversation, question_id, input, started, status) "
                    "VALUES (?, ?, ?, ?, 'running')",
                    (conversation, question_id, json.dumps(request), time.time()),
                )
                now = time.time()
                await self.journal.execute(
                    "INSERT INTO conversation_index (conversation, owner, workspace, thread_id, title, created, updated, turns) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 1) ON CONFLICT(conversation) DO UPDATE SET updated=excluded.updated, "
                    "turns=turns+1",
                    (conversation, actor.id, actor.workspace_id, thread_id, " ".join(question.split())[:80], now, now),
                )
                await self.journal.commit()
                row = await self.row("SELECT * FROM conversation_turn WHERE question_id=?", (question_id,))
            state = await self.graph.aget_state(config)
            if not state.values or (state.next and not state.interrupts):
                graph_input = None if state.values else {
                    "question": question, "question_id": question_id, "correlation_id": correlation,
                    "mode": mode, "history": await self.history(conversation, question_id), "attempts": 0,
                }
                trace = []
                token = TRACE.set(trace)
                try:
                    await self.graph.ainvoke(graph_input, config, context=Context(actor, self.gateway, self.planner))
                finally:
                    TRACE.reset(token)
                return await self.finish(actor, thread_id, row, config, trace)
            return await self.finish(actor, thread_id, row, config)

    async def finish(self, actor: Actor, thread_id: str, row: aiosqlite.Row, config: dict,
                     trace: list | None = None) -> dict:
        state = await self.graph.aget_state(config)
        values = state.values
        status = "approval_required" if state.interrupts else values["status"]
        request = json.loads(row["input"])
        response = {
            "status": status, "question_id": row["question_id"], "correlation_id": request["correlation_id"],
            "thread_id": thread_id, "workspace_id": actor.workspace_id, "actor": actor.id,
            "answer": "This operation needs approval." if state.interrupts else values.get("answer", ""),
            "tool": values.get("tool"), "result": values.get("result"),
            "approval": values.get("approval") if state.interrupts else None,
            "attempts": values.get("attempts", 0),
            # Wall-clock time can step backwards (NTP, VM clock sync); a negative latency fails validation.
            "latency_ms": max(0, round((time.time() - row["started"]) * 1000)),
        }
        if status == "error" and values.get("failure_code"):
            response["failure_code"] = values["failure_code"]
        explanation = explain_result(values.get("result")) if status == "success" else []
        if explanation:
            response["sql_explanation"] = explanation
        tool = values.get("tool") or ""
        if status == "success" and (tool.startswith("query_") or tool == "run_readonly_sql") and not values.get("variants"):
            # The executed read, so the caller can schedule it as a report (re-run under their own access).
            response["plan"] = {"tool": tool, "arguments": values.get("arguments") or {}}
        # Observed calls through the 2nd Brain Labs Synapse-generated MCP server for this turn.
        response["transport"] = getattr(self.gateway, "transport", "mcp")
        if trace:
            response["transport_trace"] = [{**item, "actor": actor.id} for item in trace[:20]]
        release = (values.get("result") or {}).get("release") if status == "success" else None
        if release:
            response["release"] = release
        if status == "clarification" and values.get("choices"):
            response["choices"] = values["choices"][:4]
        if status == "clarification" and values.get("unlock"):
            response["unlock"] = values["unlock"]
        if values.get("interpreted"):
            response["interpreted"] = values["interpreted"]
        if status == "success" and values.get("definitions"):
            response["definitions_used"] = values["definitions"]
        approval_id = values.get("approval", {}).get("approval_id") if values.get("approval") else None
        if status != "approval_required" and row["approval_id"]:
            # Waiting for a human is recorded separately from answer latency.
            response["latency_ms"] = json.loads(row["response"])["latency_ms"]
        needs_record = status != "approval_required"
        await self.journal.execute(
            "UPDATE conversation_turn SET response=?, status=?, approval_id=?, telemetry_pending=? WHERE question_id=?",
            (json.dumps(response, ensure_ascii=False), status, approval_id, needs_record, row["question_id"]),
        )
        await self.journal.commit()
        if needs_record:
            await self.sync_telemetry(actor, await self.row(
                "SELECT * FROM conversation_turn WHERE question_id=?", (row["question_id"],)))
        logger.info(
            "chat_turn workspace_id=%s actor=%s question_id=%s correlation_id=%s tool=%s status=%s",
            actor.workspace_id, actor.id, row["question_id"], request["correlation_id"], values.get("tool"), status,
        )
        return response

    async def sync_telemetry(self, actor: Actor, row: aiosqlite.Row):
        if not row["telemetry_pending"]:
            return
        response = json.loads(row["response"])
        request = json.loads(row["input"])
        await self.telemetry(actor, response, request)
        await self.journal.execute("UPDATE conversation_turn SET telemetry_pending=0 WHERE question_id=?",
                                   (row["question_id"],))
        await self.journal.commit()

    async def telemetry(self, actor: Actor, response: dict, request: dict):
        result = response.get("result") or {}
        rows = result.get("rows")
        sources = [item for item in (result.get("sources") or []) if isinstance(item, dict)]
        await self.gateway.record(actor, "questions", response["question_id"], {
            "workspace_id": actor.workspace_id, "actor": actor.id, "question_id": response["question_id"],
            "thread_id": response["thread_id"], "question": request["question"], "status": response["status"],
            "curator_opt_in": request["curator_opt_in"], "latency_ms": response["latency_ms"],
            "tools_used": [response["tool"]] if response["tool"] else [],
            "retries": max(0, response["attempts"] - 1),
            "sql": result.get("sql"),
            "row_count": min(1000, len(rows)) if isinstance(rows, list) else None,
            "source_run_id": result.get("source_run_id") or next(
                (source["source_run_id"] for source in sources if source.get("source_run_id")), None),
            "dataset_ids": result.get("dataset_ids") or [source["dataset_id"] for source in sources if source.get("dataset_id")],
            "sources": [source["object_name"] for source in sources if source.get("object_name")],
            "model_id": result.get("model_id"), "correlation_id": response["correlation_id"],
        }, response["correlation_id"])

    async def pending(self, actor: Actor, thread_id: str) -> list[dict]:
        conversation = self.conversation(actor, thread_id)
        async with self.journal.execute(
            "SELECT response FROM conversation_turn WHERE conversation=? AND status='approval_required'", (conversation,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [json.loads(row["response"]) for row in rows]

    async def decide(self, actor: Actor, thread_id: str, approval_id: str, decision: str) -> dict:
        conversation = self.conversation(actor, thread_id)
        async with self.lock(conversation):
            row = await self.row(
                "SELECT * FROM conversation_turn WHERE conversation=? AND approval_id=?", (conversation, approval_id),
            )
            if not row:
                raise ServiceError(404, "approval_not_found", "Approval is unavailable for this conversation.")
            previous = json.loads(row["response"]) if row["response"] else None
            if row["status"] != "approval_required" and previous:
                resolved = "declined" if previous["status"] == "declined" else "approved"
                if decision not in ("resume", resolved):
                    raise ServiceError(409, "approval_conflict", "This approval has already been decided.")
                await self.sync_telemetry(actor, row)
                return previous
            config = {"configurable": {"thread_id": row["question_id"]}}
            correlation_id = json.loads(row["input"])["correlation_id"]
            current = await self.graph.aget_state(config)
            if current.interrupts:
                # The backend authenticates and audits the approver before resumption.
                response = await self.gateway.approval(
                    actor, approval_id, correlation_id, None if decision == "resume" else decision,
                )
                body = response.get("data", response)
                resolved = body.get("status") or body.get("decision") or body.get("state")
                if resolved not in ("approved", "declined", "submitted", "consumed", "executed"):
                    raise ServiceError(409, "approval_pending", "The action is still waiting for approval.")
                graph_decision = "declined" if resolved == "declined" else "approved"
                await self.graph.ainvoke(Command(resume=graph_decision), config, context=Context(actor, self.gateway, self.planner))
            elif current.next:
                # Replays a previously authorized, interrupted submission using its stable execution ID.
                await self.graph.ainvoke(None, config, context=Context(actor, self.gateway, self.planner))
            return await self.finish(actor, thread_id, row, config)

    async def recover(self, actor: Actor, thread_id: str) -> dict | None:
        conversation = self.conversation(actor, thread_id)
        async with self.lock(conversation):
            row = await self.row(
                "SELECT * FROM conversation_turn WHERE conversation=? ORDER BY started DESC LIMIT 1", (conversation,),
            )
            if not row:
                return None
            config = {"configurable": {"thread_id": row["question_id"]}}
            state = await self.graph.aget_state(config)
            if row["response"] and not state.next:
                await self.sync_telemetry(actor, row)
                return json.loads(row["response"])
            if state.interrupts:
                if row["response"]:
                    return json.loads(row["response"])
                return await self.finish(actor, thread_id, row, config)
            if not state.values or state.next:
                request = json.loads(row["input"])
                graph_input = None if state.values else {
                    "question": request["question"], "question_id": row["question_id"],
                    "correlation_id": request["correlation_id"], "mode": request["mode"],
                    "history": await self.history(conversation, row["question_id"]), "attempts": 0,
                }
                await self.graph.ainvoke(graph_input, config, context=Context(actor, self.gateway, self.planner))
            return await self.finish(actor, thread_id, row, config)

    async def turn(self, actor: Actor, thread_id: str, question_id: str) -> dict:
        row = await self.row(
            "SELECT response FROM conversation_turn WHERE conversation=? AND question_id=?",
            (self.conversation(actor, thread_id), question_id),
        )
        if not row or not row["response"]:
            raise ServiceError(404, "question_not_found", "This question is unavailable in the current conversation.")
        return json.loads(row["response"])

    async def subscribe(self, actor: Actor, thread_id: str, question_id: str, frequency: str,
                        alert: dict | None) -> dict:
        """Schedule an answered read as a report. The executed read comes from this caller's journal."""
        row = await self.row(
            "SELECT input, response FROM conversation_turn WHERE conversation=? AND question_id=?",
            (self.conversation(actor, thread_id), question_id),
        )
        if not row or not row["response"]:
            raise ServiceError(404, "question_not_found", "This question is unavailable in the current conversation.")
        plan = json.loads(row["response"]).get("plan")
        if not plan:
            raise ServiceError(422, "not_schedulable", "Only successful governed reads can be scheduled.")
        body = {"question": json.loads(row["input"])["question"][:500], "tool": plan["tool"],
                "arguments": plan["arguments"], "frequency": frequency, "alert": alert}
        return await self.gateway.request("POST", self.gateway.route(actor, "subscriptions"), actor.token,
                                          correlation_id=str(uuid4()), json=body)

    async def conversations(self, actor: Actor, query: str = "") -> list[dict]:
        """The caller's own conversations in this workspace, pinned first, newest first."""
        sql = ("SELECT thread_id, title, created, updated, turns, pinned FROM conversation_index "
               "WHERE owner=? AND workspace=?")
        args: list = [actor.id, actor.workspace_id]
        if query.strip():
            sql += (" AND (title LIKE ? ESCAPE '\\' OR conversation IN (SELECT conversation FROM conversation_turn "
                    "WHERE input LIKE ? ESCAPE '\\'))")
            like = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args += [like, like]
        async with self.journal.execute(sql + " ORDER BY pinned DESC, updated DESC LIMIT 200", args) as cursor:
            return [dict(row) | {"pinned": bool(row["pinned"])} for row in await cursor.fetchall()]

    async def update_conversation(self, actor: Actor, thread_id: str, title: str | None = None,
                                  pinned: bool | None = None) -> dict:
        conversation = self.conversation(actor, thread_id)
        if not await self.row("SELECT 1 FROM conversation_index WHERE conversation=?", (conversation,)):
            raise ServiceError(404, "conversation_not_found", "That conversation doesn't exist.")
        if title is not None:
            await self.journal.execute("UPDATE conversation_index SET title=? WHERE conversation=?",
                                       (" ".join(title.split())[:80] or "Untitled", conversation))
        if pinned is not None:
            await self.journal.execute("UPDATE conversation_index SET pinned=? WHERE conversation=?",
                                       (int(pinned), conversation))
        await self.journal.commit()
        return dict(await self.row("SELECT thread_id, title, created, updated, turns, pinned FROM conversation_index "
                                   "WHERE conversation=?", (conversation,)))

    async def delete_conversation(self, actor: Actor, thread_id: str) -> None:
        """Removes the caller's view of a conversation. Audit events in the backend are kept."""
        conversation = self.conversation(actor, thread_id)
        if await self.row("SELECT 1 FROM conversation_turn WHERE conversation=? AND status IN ('running','approval_required')",
                          (conversation,)):
            raise ServiceError(409, "conversation_active", "Resolve the pending request before deleting this conversation.")
        await self.journal.execute("DELETE FROM conversation_index WHERE conversation=?", (conversation,))
        await self.journal.execute("DELETE FROM conversation_turn WHERE conversation=?", (conversation,))
        await self.journal.commit()

    async def timeline(self, actor: Actor, thread_id: str) -> list[dict]:
        async with self.journal.execute(
            "SELECT input, response FROM conversation_turn WHERE conversation=? AND response IS NOT NULL "
            "ORDER BY started DESC LIMIT 100", (self.conversation(actor, thread_id),),
        ) as cursor:
            rows = await cursor.fetchall()
        return [{"question": json.loads(row["input"])["question"], "turn": json.loads(row["response"])}
                for row in reversed(rows)]

    async def feedback(self, actor: Actor, thread_id: str, question_id: str, rating: int, correction: str | None) -> dict:
        turn = await self.turn(actor, thread_id, question_id)
        if turn["status"] == "approval_required":
            raise ServiceError(409, "approval_pending", "Resolve this turn before adding feedback.")
        feedback_id = stable_id(question_id, str(rating), correction or "")
        data = {
            "question_id": question_id, "rating": rating, "correction": correction,
            "workspace_id": actor.workspace_id, "actor": actor.id, "correlation_id": turn["correlation_id"],
        }
        return await self.gateway.record(actor, "feedback", feedback_id, data, turn["correlation_id"])

    async def recommendations(self, actor: Actor, limit: int = 4) -> list[dict]:
        """Suggest starter questions the planner can actually route for this caller.

        Reviewed verified queries come first, then one question per accessible query tool built from
        its profiled columns. Each candidate is dry-planned (nothing executes) and dropped if the
        planner would ask for clarification. Results are cached per caller and catalog state.
        """
        correlation = stable_id(actor.id, "recommendations", str(time.time()))
        catalog = await self.gateway.discover(actor, correlation)
        glossary = await self.gateway.glossary(actor, correlation)
        examples = glossary.get("examples") or []
        fingerprint = hashlib.sha256(json.dumps(
            [actor.id, actor.route_id or actor.workspace_id, sorted(tool["name"] for tool in catalog),
             sorted(example["id"] for example in examples)]).encode()).hexdigest()
        cached = self._recommended.get(fingerprint)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        candidates = [(example["question"], "verified") for example in examples[:limit]]
        preferred = ("category", "region", "segment", "reason", "status", "channel")
        for tool in catalog:
            if not tool["name"].startswith("query_"):
                continue
            meta = tool.get("_meta") or tool.get("meta") or {}
            profiled = meta.get("column_values") or {}
            column = next((name for name in preferred if name in profiled), next(iter(profiled), None))
            if column:
                candidates.append((f"Count {tool['name'][6:].replace('_', ' ')} by {column}", "catalog"))
        askable = choose_tools(catalog, "auto")
        context = {**glossary, "_discovered_tools": catalog}
        chosen, seen = [], set()
        for question, source in candidates:
            if len(chosen) >= limit or question.lower() in seen:
                continue
            seen.add(question.lower())
            try:
                plan = await getattr(self.planner, "dry_planner", self.planner).plan(question, askable, context, [], None)
            except ServiceError:
                continue
            if plan.tool:
                chosen.append({"question": question, "label": question[:60], "source": source, "tool": plan.tool})
        if len(self._recommended) > 512:
            self._recommended.clear()
        self._recommended[fingerprint] = (time.monotonic() + 600, chosen)
        return chosen

    async def activity(self, actor: Actor, after: int = 0) -> dict:
        catalog = await self.gateway.events(actor, after)
        curated = {}
        if self.gateway.curator_url:
            try:
                curated = await self.gateway.curate(actor, "GET", "activity")
            except ServiceError as exc:
                if exc.status not in {401, 403, 404, 503}:
                    raise
        return {"catalog": catalog, "curator": curated}


@asynccontextmanager
async def open_experience(settings: Settings | None = None, planner=None, gateway=None):
    settings = settings or Settings.from_env()
    planner = planner or make_planner(settings.demo)
    settings.state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # SQLite files are readable only to the service owner in new deployments.
    settings.state_path.touch(mode=0o600, exist_ok=True)
    os.chmod(settings.state_path, 0o600)
    try:
        async with (
            httpx.AsyncClient(timeout=httpx.Timeout(70, connect=5), trust_env=False) as client,
            aiosqlite.connect(settings.state_path) as journal,
            AsyncSqliteSaver.from_conn_string(str(settings.state_path)) as saver,
        ):
            journal.row_factory = aiosqlite.Row
            await journal.execute("PRAGMA busy_timeout=10000")
            gateway = gateway or Gateway(client, settings.backend_url, settings.curator_url)
            experience = Experience(gateway, planner, compile_graph(saver), journal)
            await experience.initialize()
            yield experience
    finally:
        if isinstance(planner, AzurePlanner):
            await planner.close()
