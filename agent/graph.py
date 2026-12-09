import re
from dataclasses import dataclass
from typing import TypedDict
from uuid import NAMESPACE_URL, uuid5

from jsonschema import Draft202012Validator
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from agent.followup import expand
from agent.gateway import Actor, Gateway, ServiceError
from agent.analytics import phrase
from agent.planner import choose_tools
from agent.verifier import result_contract, verify_contract


def stable_id(*parts: str) -> str:
    return str(uuid5(NAMESPACE_URL, "\x1f".join(parts)))


class State(TypedDict, total=False):
    question: str
    question_id: str
    correlation_id: str
    mode: str
    history: list[dict]
    tools: list[str]
    planner_failure: str | None
    status: str
    tool: str | None
    arguments: dict
    result: dict | None
    approval: dict | None
    approval_id: str | None
    attempts: int
    variants: list[tuple[str, dict]]
    answer: str
    failure_code: str
    contracts: list[dict]
    definitions: list[dict]
    choices: list[str]
    unlock: dict | None
    interpreted: str


def definitions_used(question: str, glossary: dict) -> list[dict]:
    """Published (reviewed, active) glossary definitions the question invokes, pinned to their record version."""
    used = {}
    for entry in glossary.get("entries", []):
        term = entry.get("term")
        if isinstance(term, str) and term and entry.get("status") != "inactive" and phrase(question, term):
            used[entry.get("id") or term] = {
                "id": entry.get("id"), "term": term, "version": entry.get("version"),
                "definition": str(entry.get("definition", ""))[:500],
                "object_name": entry.get("object_name")}
    return list(used.values())[:10]


@dataclass
class Context:
    actor: Actor
    gateway: Gateway
    planner: object


def _schema_columns(tool: dict) -> tuple[list[str], list[str]]:
    """Groupable columns and summable measures a typed query tool offers this caller (from its input schema)."""
    props = (tool.get("inputSchema") or tool.get("input_schema") or {}).get("properties", {})
    dims = props.get("group_by", {}).get("items", {}).get("enum", [])
    measures = []
    for option in props.get("metrics", {}).get("items", {}).get("oneOf", []):
        fields = option.get("properties", {})
        if "sum" in fields.get("op", {}).get("enum", []) and fields.get("column", {}).get("const"):
            measures.append(fields["column"]["const"])
    return dims, measures


CHOICE_SKIP = re.compile(r"(^|_)(id|key|date|at|time|ts|email|name|phone|flag|count)$")


async def clarify_choices(planner, question: str, tools: list[dict], glossary: dict, history: list[dict]) -> list[str]:
    """Up to four rephrasings of an unclear question, each dry-planned so it is answerable under the caller's access.

    Interactive clarification with concrete options outperforms an open question (AmbiSQL 2025; CLARITY, ACL 2026)."""
    measured, rephrased = [], []
    for tool in tools:
        if not tool.get("name", "").startswith("query_"):
            continue
        dims, measures = _schema_columns(tool)
        dims = [d for d in dims if d not in measures and not CHOICE_SKIP.search(d)][:3]
        measures = [m for m in measures if not CHOICE_SKIP.search(m)][:2]
        measured += [f"Total {m.replace('_', ' ')} by {d.replace('_', ' ')}" for d in dims for m in measures]
        table = tool["name"].removeprefix("query_").replace("_", " ")
        rephrased += [f"Count {table} by {d.replace('_', ' ')}" for d in dims[:1]]
    # Interleave so the options span different measures and dimensions rather than one measure four ways.
    candidates = [c for pair in zip(measured, rephrased + [None] * len(measured)) for c in pair if c]
    seen, choices = set(), []
    budget = 8 if type(planner).__name__ == "DemoPlanner" else 3  # bound model calls for LLM planners
    for candidate in candidates:
        key = candidate.lower()
        if key in seen or len(choices) >= 4 or budget <= 0:
            continue
        seen.add(key)
        budget -= 1
        try:
            plan = await planner.plan(candidate, tools, glossary, history, None)
        except Exception:  # an option is a convenience; never fail the turn over it
            continue
        if plan.tool:
            choices.append(candidate)
    return choices


ACCESS_QUESTION = re.compile(
    r"\b(what (data |tables |columns )?(can|may) i (see|access|query|read)|my (access|permissions|role)|"
    r"why (are|is|were) (some )?(columns?|fields?|rows?|data) (hidden|missing|withheld|masked)|what am i allowed)\b", re.I)


def access_rows(policy: dict) -> list[dict]:
    pii = policy.get("withheld_personal_columns") or {}
    limits = policy.get("limits") or {}
    return [{"setting": "Roles", "value": ", ".join(policy.get("roles", []))},
            {"setting": "Rows you see", "value": ", ".join(f"{k} = {v}" for k, v in (policy.get("row_scope") or {}).items())
             or "All rows"},
            {"setting": "Tables", "value": policy["datasets"] if isinstance(policy.get("datasets"), str)
             else ", ".join(policy.get("datasets") or [])},
            {"setting": "Personal columns withheld",
             "value": "; ".join(f"{t.split('.')[-1]}: {', '.join(c)}" for t, c in pii.items()) or "None"},
            {"setting": "Limits", "value": f"{limits.get('max_rows')} rows, ${limits.get('max_query_cost_usd')} per query"},
            {"setting": "Needs approval", "value": ", ".join(policy.get("needs_approval") or []) or "Nothing"}]


ACTION_REQUEST = re.compile(r"^\s*(please\s+)?(delete|drop|truncate|update|insert|remove|alter)\b", re.I)


async def withheld_named(ctx, state) -> str | None:
    """The question asks for a column withheld as personal data (e.g. "emails"): name it instead of a vague reply."""
    try:
        access = await ctx.gateway.access(ctx.actor, state["correlation_id"])
    except Exception:  # access is explanatory only; never fail the question on it
        return None
    words = set(re.findall(r"[a-z_]+", state["question"].lower()))
    hidden = [(t, c) for t, cols in (access.get("withheld_personal_columns") or {}).items() for c in cols]
    tokens = re.findall(r"[a-z_]+", state["question"].lower())
    first = lambda c: min((i for i, w in enumerate(tokens) if w in {c, c + "s", c + "es"}), default=len(tokens))
    exact = sorted(((t, c) for t, c in hidden if {c, c + "s", c + "es"} & words), key=lambda tc: first(tc[1]))
    # the column named first wins: "email addresses" asks for email
    loose = [(t, c) for t, c in hidden if words & ({c.replace("_", " "), *c.split("_")} - {"id", "name", "first", "last"})]
    for table, column in exact + loose:
        return f"{column.replace('_', ' ').capitalize()} ({table}.{column})"
    return None


def unlock_match(question: str, tables: list[str]) -> str | None:
    """A not-yet-shared table the question names (plural or singular), e.g. "payouts" -> archive.payouts."""
    words = set(re.findall(r"[a-z0-9]+", question.lower()))
    stem = lambda w: w[:-1] if w.endswith("s") and len(w) > 3 else w
    stems = {stem(w) for w in words}
    for table in tables:
        name = table.split(".", 1)[-1].lower()
        parts = [p for p in re.split(r"[_\W]+", name) if p]
        if parts and all(stem(p) in stems for p in parts):  # "payouts by artist" names artist_payouts
            return table
    return None


async def planner(state: State, runtime: Runtime[Context]) -> dict:
    ctx = runtime.context
    if ACCESS_QUESTION.search(state["question"]):
        try:
            policy = await ctx.gateway.access(ctx.actor, state["correlation_id"])
        except ServiceError as exc:
            return {"status": "error", "answer": exc.message, "attempts": 0, "failure_code": exc.code}
        return {"status": "access", "tool": "my_access", "arguments": {}, "attempts": 1, "approval": None,
                "approval_id": None, "answer": policy.get("summary", ""),
                "result": {"rows": access_rows(policy), "columns": ["setting", "value"], "policy": policy}}
    try:
        catalog = await ctx.gateway.discover(ctx.actor, state["correlation_id"])
        glossary = await ctx.gateway.glossary(ctx.actor, state["correlation_id"])
        askable = choose_tools(catalog, state["mode"])
        glossary = {**glossary, "_discovered_tools": catalog}
        # Approval credentials come only from the human interrupt.
        question = expand(state["question"], state["history"]) or state["question"]
        plan = await ctx.planner.plan(question, askable, glossary, state["history"], state.get("planner_failure"))
    except ServiceError as exc:
        return {"status": "error", "answer": exc.message, "attempts": 0, "failure_code": exc.code}
    attempts = state.get("attempts", 0) + 1
    base = {"attempts": attempts, "result": None, "approval": None, "approval_id": None,
            "definitions": definitions_used(question, glossary),
            **({"interpreted": question} if question != state["question"] else {})}
    if ACTION_REQUEST.search(state["question"]):  # data changes are never planned, with or without a model
        return {**base, "tool": None, "status": "clarification", "choices": [],
                "answer": "SynapseIQ only reads data: it can't delete, update or insert rows. Ask the database owner "
                          "to make that change in their own tools. I can show you the rows it would affect."}
    # The question names a table that exists in the database but isn't shared: offer to unlock it rather than
    # answer from a different table that happens to share a column name.
    if not state.get("planner_failure"):
        listed = getattr(ctx.gateway, "unlockable", None)  # gateways for fixture tests may not offer it
        unlock = unlock_match(state["question"], await listed(ctx.actor, state["correlation_id"]) if listed else [])
        shared = {tool["name"].removeprefix("query_") for tool in askable}
        if unlock and unlock.split(".", 1)[1].lower() not in shared:
            short = unlock.split(".", 1)[1]
            return {**base, "tool": None, "status": "clarification", "choices": [], "unlock": {"table": unlock},
                    "answer": f"Your database has a table {short} ({unlock}), but it isn't shared with SynapseIQ yet. "
                              "Ask the owner to add it. Once it's added, Synapse rebuilds this workspace's MCP server "
                              f"and query_{short} is available straight away."}
    if plan.tool is None and (hidden := await withheld_named(ctx, state)):
        return {**base, "tool": None, "status": "clarification", "choices": [],
                "answer": f"{hidden} is personal data, so SynapseIQ withholds it from every answer, for everyone. "
                          "You can still count or group those rows by other columns (for example by country or city)."}
    if plan.tool is None:
        refused = bool(ACTION_REQUEST.search(state["question"]))  # a declined change needs no "did you mean"
        choices = [] if refused else await clarify_choices(getattr(ctx.planner, "dry_planner", ctx.planner), state["question"], askable, glossary, state["history"])
        return {**base, "tool": None, "status": "clarification", "answer": plan.clarify, "choices": choices}
    tool = next((candidate for candidate in askable if candidate["name"] == plan.tool), None)
    variant_args = [arguments for _, arguments in plan.variants]
    inputs = variant_args or [plan.arguments]
    if (not tool or (plan.variants and (
            not plan.tool.startswith("query_") or not 2 <= len(plan.variants) <= 3
            or len({label for label, _ in plan.variants}) != len(plan.variants)
            or any(not label.strip() for label, _ in plan.variants)
    ))
            or any("approval_id" in arguments or not Draft202012Validator(tool["inputSchema"]).is_valid(arguments)
                   for arguments in inputs)):

        return {**base, "tool": None, "status": "invalid_plan",
                "planner_failure": "The previous tool or its arguments did not match the catalog schema."}
    meta = tool.get("_meta") or tool.get("meta") or {}
    contracts = [result_contract(plan.tool, arguments, meta) for arguments in inputs]
    return {**base, "tool": plan.tool, "arguments": plan.arguments,
            "variants": list(plan.variants), "contracts": contracts, "status": "execute"}


def guard_hint(exc: ServiceError) -> str:
    """Render the SQL guard's structured hint; suggestions only name readable, authorized objects."""
    details = exc.details or {}
    suggestions = [str(item) for item in details.get("did_you_mean") or [] if isinstance(item, str)][:3]
    parts = [str(details["hint"])] if isinstance(details.get("hint"), str) else []
    if suggestions:
        parts.append("Did you mean: " + ", ".join(suggestions) + "?")
    return " ".join(parts)[:300]


async def execute(state: State, runtime: Runtime[Context]) -> dict:
    ctx = runtime.context
    tool = state["tool"]
    args = dict(state["arguments"])
    if state.get("approval_id"):
        args["approval_id"] = state["approval_id"]
    execution_id = stable_id(state["question_id"], "execution")
    try:
        if state.get("variants"):
            parts = []
            for index, (period, inputs) in enumerate(state["variants"]):
                part = await ctx.gateway.execute(ctx.actor, tool, inputs, state["correlation_id"],
                                                 stable_id(execution_id, str(index)))
                contract = state.get("contracts", [{}] * len(state["variants"]))[index]
                issue = verify_contract(part, contract, ctx.actor.workspace_id, ctx.actor.id, state["correlation_id"])
                if issue and issue != "empty":
                    return {"status": "invalid_result", "failure_code": issue, "result": None}
                if any("period" in row for row in part.get("rows", [])):
                    return {"status": "invalid_result", "failure_code": "ambiguous_period_label", "result": None}
                parts.append((period, part))
            rows = [{"period": period, **row} for period, part in parts for row in part["rows"]]
            response = {**parts[0][1], "rows": rows, "row_count": len(rows),
                        "sql": None, "sql_statements": [part["sql"] for _, part in parts if part.get("sql")],
                        "periods_without_rows": [period for period, part in parts if not part["rows"]],
                        "period_sources": [{"period": period, "sources": part.get("sources", [])}
                                           for period, part in parts]}
        else:
            response = await ctx.gateway.execute(ctx.actor, tool, args, state["correlation_id"], execution_id)
    except ServiceError as exc:
        if exc.code == "approval_required" and state.get("variants"):
            return {"status": "error", "answer": "A comparison query requires approval. Ask for each period separately."}
        if exc.code == "approval_required" and exc.details.get("approval_id") and not state.get("approval_id"):
            scope = state["arguments"].get("table_ref") or state["arguments"].get("parameters")
            return {"status": "approval_required", "approval": {**exc.details, "scope": scope or tool}}
        if exc.status >= 500 and tool.startswith(("query_", "describe_")) and not state.get("approval_id"):
            return {"status": "temporary_failure", "failure_code": exc.code}
        if exc.status >= 500:
            if state.get("approval_id"):
                # A stable authorized submission is recoverable without duplicating it.
                raise
            return {"status": "error", "answer": "The tool service is temporarily unavailable.", "failure_code": exc.code}
        hint = guard_hint(exc)
        if hint and tool == "run_readonly_sql" and state.get("attempts", 0) < 2:
            # Let the planner correct its SQL using the guard's structured hint (bounded by attempts).
            return {"status": "replan", "planner_failure": f"{exc.message} {hint}", "result": None}
        answer = f"{exc.message} {hint}".strip()
        if exc.status in (401, 403):
            return {"status": "denied", "answer": answer}
        return {"status": "error", "answer": answer, "failure_code": exc.code}
    data = response.get("data", response)
    if not isinstance(data, dict):
        return {"status": "error", "answer": "The tool response format was unexpected."}
    if isinstance(data.get("dataset"), dict):
        dataset = data["dataset"]
        data = {**data, "dataset_id": dataset.get("id"), "columns": dataset.get("columns"),
                "lineage": dataset.get("lineage")}
    if isinstance(data.get("result"), dict):
        data = {**data["result"], **data}
    tools = list(dict.fromkeys([*state.get("tools", []), tool]))
    return {"status": "success", "result": data, "tools": tools, "failure_code": ""}


def approval_gate(state: State) -> dict:
    decision = interrupt(state["approval"])
    if decision == "approved":
        return {"status": "execute", "approval_id": state["approval"]["approval_id"]}
    return {"status": "declined", "answer": "The action was declined."}


def verify(state: State, runtime: Runtime[Context]) -> dict:
    if state["status"] != "success":
        return {}
    ctx = runtime.context
    contract = {} if state.get("variants") else state.get("contracts", [{}])[0]
    issue = verify_contract(state["result"], contract, ctx.actor.workspace_id, ctx.actor.id, state["correlation_id"])
    if issue == "empty":
        return {"status": "empty"}
    if issue:
        return {"status": "invalid_result", "result": None, "failure_code": issue}
    return {}


def respond(state: State) -> dict:
    status = state["status"]
    result = state.get("result") or {}
    rows = result.get("rows")
    if status == "success":
        if result.get("job_id"):
            summary = f"Job {result['job_id']} is {result.get('state', result.get('status', 'submitted'))}."
        elif isinstance(rows, list):
            summary = f"Found {len(rows)} result row{'s' if len(rows) != 1 else ''}."
            if len(rows) == 1 and isinstance(rows[0], dict) and len(rows[0]) == 1:
                column, value = next(iter(rows[0].items()))
                summary = f"{column.replace('_', ' ').capitalize()}: {value}"
        elif result.get("columns"):
            summary = f"Found {len(result['columns'])} accessible columns."
        else:
            summary = "The governed tool completed. See its result below."
        return {"answer": summary}
    if status == "access":  # the caller's own policy, read through the generated `my_access` tool
        return {"status": "success"}
    if status == "empty":
        return {"answer": "No rows matched within your current access. Check the dates or filters."}
    if status == "invalid_result":
        return {"status": "error", "result": None, "answer": "The result did not pass verification."}
    if status == "temporary_failure":
        return {"status": "error", "answer": "The data service is temporarily unavailable."}
    if status == "invalid_plan":
        return {"status": "clarification", "answer": "I could not find a valid tool plan. Which dataset and metric should I use?"}
    return {}


def after_verify(state: State) -> str:
    if (state["status"] in {"temporary_failure", "invalid_result"} and state["attempts"] < 3
            and not state.get("approval_id")
            and (state["tool"].startswith(("query_", "describe_")) or state["tool"] == "run_readonly_sql")):
        return "retry"
    return "respond"


def retry(state: State) -> dict:
    # Preserve all filters, scope, and arguments across read retries.
    return {"attempts": state["attempts"] + 1}


def compile_graph(checkpointer):
    graph = StateGraph(State, context_schema=Context)
    graph.add_node("planner", planner)
    graph.add_node("execute", execute)
    graph.add_node("approval_gate", approval_gate)
    graph.add_node("verify", verify)
    graph.add_node("respond", respond)
    graph.add_node("retry", retry)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges(
        "planner", lambda state: state["status"],
        {"execute": "execute", "clarification": "respond", "invalid_plan": "respond", "error": "respond",
         "access": "respond"},
    )
    graph.add_conditional_edges(
        "execute", lambda state: ("approval_gate" if state["status"] == "approval_required"
                                  else "planner" if state["status"] == "replan" else "verify"),
        {"approval_gate": "approval_gate", "verify": "verify", "planner": "planner"},
    )
    graph.add_conditional_edges(
        "approval_gate", lambda state: state["status"], {"execute": "execute", "declined": "respond"},
    )
    graph.add_conditional_edges("verify", after_verify, {"retry": "retry", "respond": "respond"})
    graph.add_edge("retry", "execute")
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)
