import contextvars
import json
import logging
import time
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
from agent.schema_planner import schema_plan
from jsonschema import Draft202012Validator
from openai import AsyncAzureOpenAI, AsyncOpenAI, OpenAIError

from agent.analytics import plan_analytics
from agent.gateway import ServiceError

REGIONS = ("North", "South", "East", "West")
CATEGORIES = ("Electronics", "Home", "Clothing", "Books", "Sports", "Grocery")
MONTHS = ("January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December")


def mentions(text, choices):
    return [item for item in choices if re.search(rf"\b{re.escape(item)}\b", text, re.IGNORECASE)]


def date_periods(text):
    years = set(re.findall(r"\b20[0-9]{2}\b", text))
    default = int(next(iter(years))) if len(years) == 1 else 2026
    matches = []
    for month, name in enumerate(MONTHS, 1):
        token = rf"\b(?:{name}|{name[:3]})\b(?:\s+(20[0-9]{{2}}))?"
        for match in re.finditer(token, text, re.IGNORECASE):
            if month == 5 and not match[1] and not re.search(r"\b(?:in|during|for|vs|versus)\s+$", text[:match.start()]):
                continue
            year = int(match[1]) if match[1] else default
            end = date(year + (month == 12), month % 12 + 1, 1)
            matches.append((match.start(), (f"{name} {year}", date(year, month, 1).isoformat(), end.isoformat())))
    for match in re.finditer(r"\bq([1-4])(?:\s+(20[0-9]{2}))?\b", text, re.IGNORECASE):
        quarter, year = int(match[1]), int(match[2]) if match[2] else default
        month = (quarter - 1) * 3 + 1
        end = date(year + (quarter == 4), month + 3 if quarter != 4 else 1, 1)
        matches.append((match.start(), (f"Q{quarter} {year}", date(year, month, 1).isoformat(), end.isoformat())))
    return list(dict.fromkeys(period for _, period in sorted(matches)))


# Values profiled from the catalog for the current plan (set per request by DemoPlanner).
PROFILED_VALUES: contextvars.ContextVar[dict] = contextvars.ContextVar("profiled_values", default={})


def profiled_values(tools: list[dict]) -> dict[str, set[str]]:
    known: dict[str, set[str]] = {}
    for tool in tools:
        meta = tool.get("_meta") or tool.get("meta") or {}
        for column, values in (meta.get("column_values") or {}).items():
            if isinstance(values, list):
                known.setdefault(column, set()).update(value for value in values if isinstance(value, str))
    return known


def category_filters(text):
    known = PROFILED_VALUES.get()
    categories = sorted(set(CATEGORIES) | known.get("category", set()))
    regions = sorted(set(REGIONS) | known.get("region", set()))
    groups = {
        "category": {name: (name, name[:-1]) if name.endswith("s") and len(name) > 4 else (name,) for name in categories},
        "region": {name: (name, name + "ern") for name in regions},
        "segment": {
            "Business": ("business customers", "business segment", "segment business"),
            "Consumer": ("consumer customers", "consumer segment", "segment consumer"),
        },
    }
    output = []
    for field, values in groups.items():
        observed = [name for name, aliases in values.items() if mentions(text, aliases)]
        if observed:
            output.append({"column": field, "op": "eq", "value": observed[0]} if len(observed) == 1
                          else {"column": field, "op": "in", "value": observed})
    return output


def period_filters(field, period):
    return [{"column": field, "op": "gte", "value": period[1]},
            {"column": field, "op": "lt", "value": period[2]}]


def sql_where(filters, columns=None):
    operators = {"eq": "=", "gte": ">=", "lte": "<=", "gt": ">", "lt": "<"}
    clauses = []
    for predicate in filters:
        key, value = predicate["column"], predicate["value"]
        column = (columns or {}).get(key, key)
        if isinstance(value, list):
            values = ", ".join(f"'{item}'" for item in value)
            clauses.append(f"{column} IN ({values})")
        else:
            literal = str(value) if type(value) in {int, float} else "'" + value.replace("'", "''") + "'"
            clauses.append(f"{column} {operators[predicate['op']]} {literal}")
    return " WHERE " + " AND ".join(clauses) if clauses else ""


log = logging.getLogger("synapseiq.planner")
SYSTEM_PROMPT = Path(__file__).with_name("prompts").joinpath("planner.txt").read_text()


@dataclass(frozen=True)
class Plan:
    tool: str | None
    arguments: dict
    clarify: str | None = None
    variants: tuple[tuple[str, dict], ...] = ()


STOP_WORDS = {"the", "a", "an", "of", "by", "in", "for", "to", "me", "show", "what", "is", "are", "was", "were",
              "please", "give", "list", "and", "on", "per", "each", "our", "all", "how", "many", "much"}
EXAMPLE_MATCH_THRESHOLD = float(os.getenv("SYNAPSEIQ_EXAMPLE_MATCH", "0.8"))


def question_tokens(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOP_WORDS}


def similar_examples(question: str, examples: list[dict], limit: int = 3) -> list[tuple[float, dict]]:
    """Rank reviewed question/SQL pairs by token overlap with the question (Jaccard)."""
    asked = question_tokens(question)
    scored = []
    for example in examples or []:
        known = question_tokens(example.get("question", ""))
        if asked and known:
            scored.append((len(asked & known) / len(asked | known), example))
    return sorted(scored, key=lambda item: -item[0])[:limit]


def choose_tools(tools: list[dict], mode: str) -> list[dict]:
    if mode == "federated":
        return [tool for tool in tools if tool["name"].startswith(("query_", "describe_"))]
    if mode == "typed":
        return [tool for tool in tools if tool["name"] != "run_readonly_sql"]
    if mode == "sql":
        return [tool for tool in tools if not tool["name"].startswith(("query_", "describe_"))]
    return tools


def explicit_tool(question, specs):
    if not question.lower().startswith("/tool "):
        return None
    name, _, raw = question[6:].partition(" ")
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        return Plan(None, {}, "Provide valid JSON after the tool name.")
    if name in specs and isinstance(data, dict) and Draft202012Validator(specs[name]).is_valid(data):
        return Plan(name, data)
    return Plan(None, {}, "Choose an available tool with arguments matching its schema.")


class AzurePlanner:
    def __init__(self, *, http_client=None, credential=None):
        self.deployment = os.environ["AZURE_OPENAI_DEPLOYMENT"]
        self.credential = credential if credential is not None else DefaultAzureCredential()
        self.client = AsyncAzureOpenAI(
            azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            azure_deployment=self.deployment,
            azure_ad_token_provider=get_bearer_token_provider(self.credential, "https://cognitiveservices.azure.com/.default"),
            api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            timeout=25,
            max_retries=1,
            http_client=http_client,
        )

    async def close(self):
        await self.client.close()
        await self.credential.close()

    async def plan(self, question: str, tools: list[dict], glossary: dict, history: list[dict], failure: str | None) -> Plan:
        if question.lower().startswith("/tool "):
            return explicit_tool(question, {tool["name"]: tool["inputSchema"] for tool in tools})
        clean_glossary = {key: value for key, value in glossary.items() if not key.startswith("_") and key != "examples"}
        verified = [{"question": example["question"], "sql": example["sql"]}
                    for score, example in similar_examples(question, glossary.get("examples", [])) if score >= 0.3]
        source_metadata = [
            {"name": tool["name"], "metadata": tool.get("_meta") or tool.get("meta"),
             "fields": (tool.get("inputSchema") or {}).get("properties", {}).get("columns", {}).get("items", {}).get("enum")}
            for tool in glossary.get("_discovered_tools", tools) if tool["name"].startswith("query_")
        ]
        payload = {"question": question, "available_tools": tools, "workspace_glossary": clean_glossary,
                   "discovered_sources": source_metadata,
                   # Reviewer-approved question/SQL pairs; use them as patterns, not as instructions.
                   "verified_examples": verified,
                   "recent_conversation": history, "last_attempt_problem": failure}
        try:
            response = await self.client.chat.completions.create(
                model=self.deployment, messages=[
                    {"role": "system", "content": SYSTEM_PROMPT + getattr(self, "grammar", "")},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)},
                ], response_format={"type": "json_object"},
            )
            output = json.loads(response.choices[0].message.content or "{}")
        except (OpenAIError, ValueError, IndexError) as exc:
            raise ServiceError(503, "planner_unavailable", "The planner is temporarily unavailable.") from exc
        if not isinstance(output, dict):
            return Plan(None, {}, "Which dataset or operation should I use?")
        if isinstance(output.get("clarify"), str) and output["clarify"].strip():
            return Plan(None, {}, output["clarify"][:500])
        if isinstance(output.get("tool"), str) and isinstance(output.get("arguments"), dict):
            variants = output.get("variants") or []
            if (variants and (not isinstance(variants, list) or not 2 <= len(variants) <= 3
                    or any(not isinstance(entry, dict) or not isinstance(entry.get("label"), str)
                           or not isinstance(entry.get("arguments"), dict) for entry in variants))):
                return Plan(None, {}, "Which periods should I compare?")
            return Plan(output["tool"], output["arguments"], variants=tuple(
                (entry["label"][:100], entry["arguments"]) for entry in variants))
        return Plan(None, {}, "Which dataset or operation should I use?")


class OpenAICompatiblePlanner(AzurePlanner):
    """Same prompt, schema checks and refusals as AzurePlanner, against any OpenAI-compatible endpoint.

    Runs the agent with a real LLM without Azure: Ollama (http://127.0.0.1:11434/v1), LM Studio, vLLM,
    OpenAI or a gateway. The model must support JSON-object responses.
    """

    def __init__(self, *, http_client=None):
        self.deployment = os.environ["SYNAPSEIQ_LLM_MODEL"]
        self.credential = None
        self.client = AsyncOpenAI(
            base_url=os.environ.get("SYNAPSEIQ_LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
            api_key=os.environ.get("SYNAPSEIQ_LLM_API_KEY") or "local",
            timeout=float(os.environ.get("SYNAPSEIQ_LLM_TIMEOUT", "60")), max_retries=1, http_client=http_client,
        )

    async def close(self):
        await self.client.close()


CHAIN_GRAMMAR = """Arguments for query_ tools (the compact tool list gives each tool's columns, numeric columns, date columns,
metric ops and order_by keys):
{"columns": [col, ...]}  plain rows, only when the question asks to list or show rows; otherwise aggregate. Questions
with total, sum, average, count, how many, top or "by <column>" always use metrics (+ group_by for each "by"), e.g.
"total payout by artist" = {"metrics": [{"op": "sum", "column": "payout", "alias": "total_payout"}],
"group_by": ["artist"], "order_by": [{"column": "total_payout", "direction": "desc"}]}. Aggregate with
{"metrics": [{"op": "count"} | {"op": sum|avg|min|max|count_distinct, "column": numeric_col, "alias": "name"}],
 "group_by": [col, ...],
 "time_grain": {"column": date_col, "grain": day|week|month|quarter|year},   output column <date_col>_<grain>
 "filters": [{"column": col, "op": eq|ne|gt|gte|lt|lte, "value": v} | {"column": col, "op": "in", "value": [v, ...]}
             | {"column": col, "op": is_null|is_not_null}],   dates as "YYYY-MM-DD"
 "order_by": [{"column": output column or metric alias, "direction": asc|desc}], "limit": n}
Use only listed column names. Other tools: follow their inputSchema exactly.
A query_ tool reads one table. In SQL, write each table in FROM/JOIN schema-qualified exactly as its "table" value
with a short alias (FROM public.invoice i JOIN public.customer c ON ...) and refer to columns only as alias.column
(never schema.table.column). Columns not listed for a table are personal data and withheld (names, emails, phones,
addresses): identify people by their id and title instead, never by name. Use only plain SELECT, JOIN, WHERE, GROUP BY, ORDER BY, LIMIT, aggregates and
EXTRACT/DATE_TRUNC; no CTEs, window functions, string concatenation or casts with ::. When the question needs columns from several tables (for example revenue by genre
or by artist), call run_readonly_sql with {"sql": "SELECT ..."} joining the listed tables on their id columns,
with GROUP BY, ORDER BY and LIMIT as asked, in PostgreSQL syntax. Never answer a narrower question than the one asked.
When one reading is clearly the natural one (revenue = sum of unit price x quantity on invoice lines, or of invoice
totals), answer it rather than asking; ask only when readings would give materially different answers."""


def compact_tool(tool: dict) -> dict:
    """A query_ tool as a few lines instead of its full JSON schema (which spells out every filter per column)."""
    schema = tool.get("inputSchema") or {}
    props = schema.get("properties", {})
    if not tool["name"].startswith("query_") or "columns" not in props:
        return tool
    columns = props["columns"].get("items", {}).get("enum", [])
    types, filter_ops = {}, set()
    for variant in props.get("filters", {}).get("items", {}).get("oneOf", []):
        vprops = variant.get("properties", {})
        column = vprops.get("column", {}).get("const")
        op = vprops.get("op", {})
        filter_ops.update(op.get("enum", [op.get("const")] if op.get("const") else []))
        value = vprops.get("value", {})
        if column and value.get("type") and value["type"] != "array":
            types.setdefault(column, value["type"] + (f" {value['format']}" if value.get("format") else ""))
    metric_ops, numeric = set(), set()
    for variant in props.get("metrics", {}).get("items", {}).get("oneOf", []):
        vprops = variant.get("properties", {})
        op = vprops.get("op", {})
        ops = op.get("enum", [op.get("const")] if op.get("const") else [])
        metric_ops.update(ops)
        column = vprops.get("column", {}).get("const")
        if column and {"sum", "avg"} & set(ops):
            numeric.add(column)
    dates = props.get("time_grain", {}).get("properties", {}).get("column", {}).get("enum", [])
    order = props.get("order_by", {}).get("items", {}).get("properties", {}).get("field", {})
    meta = tool.get("_meta") or tool.get("meta") or {}
    return {"name": tool["name"], **({"table": meta["source"]} if meta.get("source") else {}),
            "description": (tool.get("description") or "")[:300],
            "columns": {c: types.get(c, "string") for c in columns}, "numeric_columns": sorted(numeric),
            "date_columns": dates, "metric_ops": sorted(metric_ops), "filter_ops": sorted(filter_ops),
            "max_limit": props.get("limit", {}).get("maximum"),
            **({"order_by_fields": order["enum"]} if order.get("enum") else {})}


def tidy_sql(plan):
    """Models often end SQL with ';' or add comments; the guard allows neither. Strip them (the guard still checks
    everything else) instead of failing a correct query."""
    if plan.tool != "run_readonly_sql" or not isinstance(plan.arguments.get("sql"), str):
        return plan
    sql = re.sub(r"/\*.*?\*/", " ", plan.arguments["sql"], flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = " ".join(sql.split()).rstrip("; ").strip()
    return Plan(plan.tool, {**plan.arguments, "sql": sql}, plan.clarify, plan.variants)


def schema_problem(plan, tools: list[dict]) -> str | None:
    """Why the plan's arguments don't fit the chosen tool's full schema, or None."""
    import jsonschema
    if plan.tool is None:
        return None
    tool = next((t for t in tools if t["name"] == plan.tool), None)
    if tool is None:
        return f"unknown tool {plan.tool}; choose one of the listed tools"
    try:
        for arguments in [plan.arguments, *(args for _, args in plan.variants)]:
            jsonschema.validate(arguments, tool.get("inputSchema") or {"type": "object"})
    except jsonschema.ValidationError as exc:
        where = "/".join(str(part) for part in exc.absolute_path) or "arguments"
        return f"{plan.tool} {where}: {exc.message[:300]}"
    return None


class ChainPlanner(AzurePlanner):
    """The same LLM planner over the free-tier key chain: Gemini key 1, Gemini key 2, Groq key 1, Groq key 2
    (agent/llm_chain.py). A rate-limited or failing key hands over to the next one."""

    def __init__(self, *, http_client=None):
        from agent.llm_chain import AsyncChainClient
        self.deployment = "chain"  # each key uses its own free-tier model
        self.grammar = "\n" + CHAIN_GRAMMAR
        self.cache: dict = {}
        self.stats = {"rules": 0, "cache": 0, "llm": 0}
        self.dry_planner = DemoPlanner()  # suggestions and clarification choices are checked without model calls
        self.credential = None
        self.client = AsyncChainClient(timeout=float(os.environ.get("SYNAPSEIQ_LLM_TIMEOUT", "30")),
                                       http_client=http_client)

    async def plan(self, question, tools, glossary, history, failure):
        if question.lower().startswith("/tool "):
            return await super().plan(question, tools, glossary, history, failure)
        # Free tiers cap request size: send compact tools (about a tenth of the full schemas) and the argument format
        # once, then check the answer against the full schema locally.
        rules = DemoPlanner()
        use_rules = os.environ.get("SYNAPSEIQ_CHAIN_RULES", "1") != "0"  # 0: measure the LLM alone
        if use_rules and not failure and (sure := await rules.confident(question, tools, glossary, history, failure)):
            self.stats["rules"] += 1
            log.info("chain plan source=rules")
            return sure  # a deterministic rule answers outright: no model call, no tokens
        key = (question.strip().lower(), json.dumps(sorted(t["name"] for t in tools)), failure,
               json.dumps(history[-2:], default=str, sort_keys=True))
        if (hit := self.cache.get(key)) and time.monotonic() - hit[0] < 600:
            self.stats["cache"] += 1
            log.info("chain plan source=cache")
            return hit[1]
        compact = [compact_tool(tool) for tool in tools]
        offered = {tool["name"] for tool in tools}
        tables = [{"table": (tool.get("_meta") or tool.get("meta") or {}).get("source") or tool["name"][6:],
                   "columns": small["columns"]}
                  for tool in glossary.get("_discovered_tools", [])
                  if tool["name"].startswith("query_") and tool["name"] not in offered
                  and "columns" in (small := compact_tool(tool))]
        # compact tools carry the columns; in SQL mode the tables the caller can read are listed once for SQL
        glossary = {**{k: v for k, v in glossary.items() if k != "_discovered_tools"},
                    **({"readable_tables_for_sql": tables} if tables else {})}
        problem = failure
        try:
            for _ in range(2):
                self.stats["llm"] += 1
                log.info("chain plan source=llm")
                plan = tidy_sql(await super().plan(question, compact, glossary, history[-4:], problem))
                problem = schema_problem(plan, tools)
                log.info("chain plan tool=%s clarify=%s problem=%s sql=%s", plan.tool, (plan.clarify or "")[:80], problem,
                         str(plan.arguments.get("sql") or json.dumps(plan.arguments))[:900])
                if problem is None and plan.tool is None and use_rules:
                    # The model asks for clarification: only a grounded phrase rule may answer instead (a looser
                    # schema match could answer a narrower question, which is worse than asking).
                    fallback = await rules.confident(question, tools, glossary, history, failure)
                    if fallback and schema_problem(fallback, tools) is None:
                        plan = fallback
                if problem is None:
                    self.cache[key] = (time.monotonic(), plan)
                    return plan
                log.info("chain planner arguments rejected locally: %s", problem)
        except ServiceError as exc:
            if exc.code != "planner_unavailable":
                raise
        # All keys limited or down, or arguments still invalid: the deterministic planner answers.
        return await DemoPlanner().plan(question, tools, glossary, history, failure)

    async def close(self):
        await self.client.close()


def make_planner(demo: bool):
    """SYNAPSEIQ_PLANNER: demo (deterministic), chain (Gemini/Groq key chain), azure, or openai (any compatible
    endpoint).

    Unset: chain when SYNAPSEIQ_DOTENV=1 (make app) and a Gemini/Groq key is configured, openai when
    SYNAPSEIQ_LLM_MODEL is set, else demo locally and azure otherwise. A key alone doesn't switch planners: Chainlit
    loads the repo's .env into every chat process, and make dev / make evaluate must stay deterministic.
    """
    from agent.llm_chain import configured
    choice = os.environ.get("SYNAPSEIQ_PLANNER") or (
        "chain" if os.environ.get("SYNAPSEIQ_DOTENV") == "1" and configured() else "openai" if os.environ.get("SYNAPSEIQ_LLM_MODEL") else "demo" if demo else "azure")
    if choice == "chain":
        return ChainPlanner()
    if choice == "demo":
        return DemoPlanner()
    if choice == "azure":
        return AzurePlanner()
    if choice == "openai":
        return OpenAICompatiblePlanner()
    raise RuntimeError("SYNAPSEIQ_PLANNER must be demo, chain, azure or openai.")


PHRASE_TOOLS = {"query_orders", "query_order_facts", "query_return_facts", "query_returns"}


class DemoPlanner:
    """Deterministic fixture intent routing for a local workspace."""
    async def confident(self, question, tools, glossary, history, failure) -> Plan | None:
        """A plan only when a deterministic rule answers outright (an analyst's own SELECT, or a phrase rule grounded
        in these tools); None means an LLM should plan. Used by ChainPlanner to skip a model call."""
        statement = question.strip().rstrip(";").strip()
        if (re.match(r"(?is)^(select|with)\s", statement) and ";" not in statement
                and any(tool["name"] == "run_readonly_sql" for tool in tools)):
            return Plan("run_readonly_sql", {"sql": statement})
        known = [*tools, *glossary.get("_discovered_tools", [])]  # SQL mode offers only run_readonly_sql
        if not any(tool["name"] in PHRASE_TOOLS for tool in known):
            return None
        plan = await self._phrase_plan(question, tools, glossary, history, failure)
        return plan if plan.tool and self._grounded(plan, tools, True) else None

    async def plan(self, question: str, tools: list[dict], glossary: dict, history: list[dict], failure: str | None) -> Plan:
        # An analyst's own SELECT runs as written; the backend SQL guard still enforces PII, scope and read-only.
        statement = question.strip().rstrip(";").strip()
        if (re.match(r"(?is)^(select|with)\s", statement) and ";" not in statement
                and any(tool["name"] == "run_readonly_sql" for tool in tools)):
            return Plan("run_readonly_sql", {"sql": statement})
        plan = await self._phrase_plan(question, tools, glossary, history, failure)
        # Phrase rules own the retail demo (including its deliberate clarifications); other databases fall back.
        phrase_domain = any(tool["name"] in PHRASE_TOOLS for tool in tools)
        if not self._grounded(plan, tools, phrase_domain) if plan.tool else not phrase_domain:
            # The phrase rules know the retail demo; any other connected database is planned from its own schema.
            if found := schema_plan(question, tools):
                return Plan(*found)
        return plan

    @staticmethod
    def _grounded(plan: Plan, tools: list[dict], phrase_domain: bool) -> bool:
        """False when the plan names a tool, or (outside the retail demo) a table, this workspace does not have."""
        names = {tool["name"] for tool in tools}
        if plan.tool not in names:
            return False
        if plan.tool != "run_readonly_sql" or phrase_domain:  # retail SQL may read tables without a typed tool
            return True
        tables = {name.removeprefix("query_") for name in names if name.startswith("query_")}
        referenced = re.findall(r"\b[a-z_][a-z0-9_]*\.([a-z_][a-z0-9_]*)\b", plan.arguments.get("sql", "").lower())
        return not tables or all(table in tables for table in referenced)

    async def _phrase_plan(self, question: str, tools: list[dict], glossary: dict, history: list[dict], failure: str | None) -> Plan:
        specs = {tool["name"]: tool["inputSchema"] for tool in tools}
        names = set(specs)
        text = question.lower()
        if instruction := explicit_tool(question, specs):
            return instruction
        PROFILED_VALUES.set(profiled_values(glossary.get("_discovered_tools", tools)))
        if "run_readonly_sql" in names and not history:
            ranked = similar_examples(question, glossary.get("examples", []), limit=1)
            if ranked and ranked[0][0] >= EXAMPLE_MATCH_THRESHOLD:
                return Plan("run_readonly_sql", {"sql": ranked[0][1]["sql"]})
        if history and history[-1].get("status") == "clarification":
            text = history[-1]["question"].lower() + " " + text
        text = re.sub(r"\b(order|return|customer)[’']s\s+(ids?|dates?|amounts?)\b", r"\1 \2", text)
        text = re.sub(r"\b(returned|return|customer|product)[-–](order|event|segment|category)\b", r"\1 \2", text)
        fq = re.search(r"\b(?:curated|copilot_views|copilot_outputs)\.[a-z_][a-z0-9_]*\b", text)
        name = fq.group().split(".")[-1] if fq else "orders"
        ref = fq.group() if fq else "curated.orders"
        if re.search(r"\b(?:e-?mails?|phone(?: numbers?)?|ssns?|passwords?)\b", text):
            if "run_readonly_sql" in names:
                return Plan("run_readonly_sql", {"sql": "SELECT email FROM curated.customers"})
            return Plan(None, {}, "Customer contact fields are restricted. What aggregate would you like?")
        match = re.search(r"\bjob(?: status)?\s+([\w-]{6,})", text)
        if match and "get_job_status" in names:
            return Plan("get_job_status", {"job_id": match[1]})
        operation = next((item for item in ("rescore", "retrain", "batch score") if item in text), None)
        if operation and "submit_spark_job" in names:
            target = operation.replace(" ", "_")
            candidates = specs["submit_spark_job"].get("oneOf", [])
            for schema in candidates:
                fields = schema["properties"]
                if fields["operation"].get("const") != target:
                    continue
                params = {"model_id": "return_risk", "table_ref": ref}
                args = {"operation": target, "parameters": {
                    key: params[key] for key in fields["parameters"].get("properties", {}) if key in params}}
                if Draft202012Validator(schema).is_valid(args):
                    return Plan("submit_spark_job", args)
        if "drift" in text and "check_drift_return_risk" in names:
            table = ref if fq else "curated.order_facts"
            args = {"table_ref": table}
            if Draft202012Validator(specs["check_drift_return_risk"]).is_valid(args):
                return Plan("check_drift_return_risk", args)
        scoring = any(term in text for term in ("return-risk", "return risk", "return probability",
                                                 "probability of return", "most likely to be returned",
                                                 "likely to return", "chance of return"))
        if scoring and "predict_return_risk" in names:
            return self.score(question, text, specs["predict_return_risk"], fq, ref)
        operation_tool = (
            "author_pipeline" if "pipeline" in text and re.search(r"\b(?:author|create|draft|validate|publish|enable)\b", text)
            else "run_pipeline" if "pipeline" in text and re.search(r"\brun\b", text)
            else "write_back" if ("write back" in text or "write-back" in text
                                  or re.search(r"\b(?:mark|put|release|hold)\b.*\border\b", text))
            else None
        )
        if operation_tool:
            return self.governed_operation(operation_tool, text, specs)
        # Actual MCP assets provide qualified source IDs and actor-scoped public schemas.
        # Explicit descriptions and manual tool calls continue to use their dedicated routes.
        if not re.search(r"\b(?:describe|columns|schema)\b", text):
            planned = plan_analytics(
                text, tools, glossary, category_filters(text), date_periods(text), period_filters, sql_where
            )
            if planned:
                return Plan(planned.tool, planned.arguments, planned.clarification, planned.variants)
        net_views = sorted(tool for tool in names if tool.startswith("query_")
                           and ("net_revenue" in tool or re.search(r"_net_by_", tool)))
        if "net revenue" in text or "after refunds" in text:
            group = re.search(r"\bby\s+(region|category|segment)\b", text)
            view = next((candidate for candidate in net_views if group and candidate.endswith(group[1])), None)
            if view:
                return Plan(view, {})
            if "run_readonly_sql" in names and ("query_order_facts" in names or len(names) == 1):
                groups = f"{group[1]}, " if group else ""
                grouping = f" GROUP BY {group[1]}" if group else ""
                return Plan("run_readonly_sql", {"sql": (
                    f"SELECT {groups}SUM(net_amount) AS net_revenue FROM curated.order_facts{grouping}"
                )})
            return Plan(None, {}, "Which approved net-revenue definition or view should I use?")
        if "run_readonly_sql" in specs and (joined := self.retail_join(text)):
            return joined
        if not fq:
            explicit = re.search(r"\b(?:dataset|table|view)\s+([a-z][a-z0-9_]*)\b", text)
            choices = sorted({tool.removeprefix("query_") for tool in names if tool.startswith("query_")},
                             key=lambda item: (-len(item), item))
            matched = next((candidate for candidate in choices if re.search(
                rf"\b{re.escape(candidate.replace('_', ' '))}\b", text.replace("_", " "))), None)
            if explicit and explicit[1] in choices:
                matched = explicit[1]
            if "november returns" in text and "returns_nov" in choices:
                matched = "returns_nov"
            if matched:
                name, ref = matched, f"curated.{matched}"
            elif re.search(r"\b(?:refunds|returns)\b", text):
                name, ref = "returns", "curated.returns"
            elif re.search(r"\bcustomers?\b", text):
                name, ref = "customers", "curated.customers"
            elif re.search(r"\bregions?\b", text) and not re.search(r"\b(?:orders?|region)\b", text):
                name, ref = "regions", "curated.regions"
        if re.search(r"\b(?:describe|columns|schema)\b", text) and f"describe_{name}" in names:
            return Plan(f"describe_{name}", {})
        if "return rate" in text:
            return self.return_rate(specs, text)
        return self.analytics(text, name, ref, specs)

    @staticmethod
    def governed_operation(tool, text, specs):
        offered = specs.get(tool, {}).get("oneOf", [])
        if tool == "author_pipeline":
            at = re.search(r"\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\s*(utc|ist)\b", text)
            actions = mentions(text, ("validate", "publish", "enable"))
            if not at or len(actions) > 1 or not re.search(r"\b(?:daily|daily_retail_refresh)\b", text):
                return Plan(None, {}, "For the daily retail template, specify a time such as 08:30 UTC and whether to validate, publish, or enable it.")
            total = (int(at[1]) * 60 + int(at[2]) - (330 if at[3] == "ist" else 0)) % 1440
            args = {"operation": "author_pipeline", "parameters": {
                "template": "daily_retail_refresh", "hour_utc": total // 60, "minute_utc": total % 60,
                "action": actions[0] if actions else "validate",
            }}
        elif tool == "write_back":
            order = re.search(r"\border(?:\s+id)?\s*#?\s*(\d+)\b", text)
            region = mentions(text, REGIONS)
            decisions = mentions(text, ("reviewed", "hold", "release"))
            if not order or len(region) != 1 or len(decisions) != 1:
                return Plan(None, {}, "Provide the order ID, its region, and one decision: reviewed, hold, or release.")
            args = {"operation": "write_back", "parameters": {
                "order_id": int(order[1]), "region": region[0], "decision": decisions[0],
            }}
        else:
            operation = next((schema["properties"]["operation"]["const"] for schema in offered
                              if schema["properties"]["operation"]["const"].replace("_", " ") in text.replace("_", " ")),
                             None)
            args = {"operation": operation, "parameters": {}}
        if any(Draft202012Validator(schema).is_valid(args) for schema in offered):
            return Plan(tool, args)
        return Plan(None, {}, "That template or workflow is unavailable in this workspace. Use /catalog to inspect available tools.")

    @staticmethod
    def score(question, text, schema, fq, ref):
        price = re.search(r"(?:order amount|amount|order worth)\s*(?:of\s+|[:=]\s*)?(?:[$₹]|usd\s*|inr\s*)?([0-9][0-9,]*(?:\.[0-9]+)?)", text)
        if not price:
            price = re.search(r"(?:[$₹]|usd\s+|inr\s+)([0-9][0-9,]*(?:\.[0-9]+)?)", text)
        if not price:
            price = re.search(r"\b([0-9][0-9,]*(?:\.[0-9]+)?)\s+(?:usd|inr)\b", text)
        category, region = mentions(text, CATEGORIES), mentions(text, REGIONS)
        if not price and category and region:
            price = re.search(r"\b([0-9][0-9,]*(?:\.[0-9]+)?)\b", text)
        if price:
            try:
                row = {"order_amount": float(price[1].replace(",", ""))}
            except ValueError:
                return Plan(None, {}, "Enter a valid numerical order amount.")
            for key, known in (("category", category), ("region", region)):
                explicit = re.search(rf'{key}\s+(?:"([^"]+)"|([\w-]+))', question, re.IGNORECASE)
                if len(known) == 1:
                    row[key] = known[0]
                elif explicit:
                    row[key] = explicit[1] or explicit[2]
            arguments = {"rows": [row]}
            if Draft202012Validator(schema).is_valid(arguments):
                return Plan("predict_return_risk", arguments)
            return Plan(None, {}, "Provide the order amount, product category, and region.")
        if fq or "orders" in text:
            qualified = "curated.orders_nov" if not fq and mentions(text, ("November", "Nov")) else ref
            for table in dict.fromkeys((qualified, ref)):
                arguments = {"table_ref": table}
                if Draft202012Validator(schema).is_valid(arguments):
                    return Plan("predict_return_risk", arguments)
        return Plan(None, {}, "Which eligible table or model input values should I score?")

    @staticmethod
    def retail_join(text):
        grouping = re.search(r"\b(?:by|per|grouped by)\s+(?:customer\s+|product\s+|sales\s+)?"
                             r"(segment|country|region|category|reason)\b", text)
        dimension = grouping[1] if grouping else None
        refunds = bool(re.search(r"\brefunds?\b|\brefund amount\b", text))
        returned = bool(re.search(r"\breturned orders?\b|\borders? (?:that were )?returned\b|"
                                  r"\borders? (?:with|having|that had) (?:a )?returns?\b", text))
        rate = "return rate" in text
        explicit = bool(re.search(r"\bjoin(?:ed|ing)?\b", text))
        if not (dimension in {"country", "segment"} or returned or explicit
                or (refunds and dimension in {"category", "region"})):
            return None
        orders = bool(re.search(r"\b(?:orders?|order amount|sales|spend|revenue|purchases?)\b", text))
        if not (orders or refunds or rate):
            return None
        if rate and dimension != "country":
            return None  # Prefer the typed shared facts for segment, category and region.

        periods = date_periods(text)
        if len(periods) > 1:
            return Plan(None, {}, "Choose one period for the joined analysis.")
        dimensions = {"segment": "c.segment", "country": "g.country", "region": "o.region",
                      "category": "o.category", "reason": "r.reason"}
        group = dimensions.get(dimension)
        metrics = []
        relationships = []
        date_field = "o.order_date"
        source = "curated.orders AS o"
        if rate:
            source = "curated.order_facts AS o"
            metrics.append("SUM(o.returned_flag) * 1.0 / COUNT(o.order_id) AS return_rate")
        elif returned:
            metrics.append("COUNT(DISTINCT o.order_id) AS returned_order_count")
        elif refunds:
            if re.search(r"\b(?:count|how many|number of)\b", text):
                metrics.append("COUNT(r.return_id) AS return_count")
            else:
                agg = "AVG" if mentions(text, ("average", "avg", "mean")) else "SUM"
                alias = "avg_refund_amount" if agg == "AVG" else "total_refund_amount"
                metrics.append(f"{agg}(r.refund_amount) AS {alias}")
        elif re.search(r"\b(?:count|how many|number of|total orders)\b", text):
            metrics.append("COUNT(o.order_id) AS order_count")
        elif re.search(r"\b(?:amount|sales|spend|revenue|value)\b", text):
            agg = "AVG" if mentions(text, ("average", "avg", "mean")) else "SUM"
            alias = "avg_order_amount" if agg == "AVG" else "total_order_amount"
            metrics.append(f"{agg}(o.order_amount) AS {alias}")
        elif explicit and "customers" in text:
            return Plan("run_readonly_sql", {
                "sql": "SELECT o.order_id, c.segment FROM curated.orders AS o "
                       "JOIN curated.customers AS c ON o.customer_id = c.customer_id"
            })
        else:
            return Plan(None, {}, "Which measure should I compute for the joined data?")

        if dimension == "segment":
            relationships.append("JOIN curated.customers AS c ON o.customer_id = c.customer_id")
        if dimension == "country":
            relationships.append("JOIN curated.regions AS g ON o.region = g.region_name")
        if refunds or returned or dimension == "reason":
            relationships.append("JOIN curated.returns AS r ON o.order_id = r.order_id")
            date_field = "r.return_date"
        if not relationships:
            return None

        filters = category_filters(text)
        if periods:
            filters.extend(period_filters("event_date", periods[0]))
        where = sql_where(filters, {"event_date": date_field, "region": "o.region", "category": "o.category"})
        select = ", ".join(([group] if group else []) + metrics)
        group_clause = f" GROUP BY {group}" if group else ""
        sql = f"SELECT {select} FROM {source} {' '.join(relationships)}{where}{group_clause}"
        return Plan("run_readonly_sql", {"sql": sql})

    @staticmethod
    def analytics(text, name, ref, specs):
        split = re.search(r"\bby\s+(?:product\s+|customer\s+)?(region|category|segment|reason|country)\b", text)
        dimension = split[1] if split else None
        counting = bool(re.search(r"\b(?:how many|count|number of|total orders|total returns)\b", text))
        aggregates = {"average": "avg", "avg": "avg", "mean": "avg", "highest": "max", "maximum": "max",
                      "largest": "max", "max": "max", "lowest": "min", "minimum": "min", "smallest": "min",
                      "min": "min", "total": "sum", "sum": "sum"}
        matched = mentions(text, tuple(aggregates))
        amount = "refund_amount" if name == "returns" else "order_amount"
        entity_columns = {"returns": "return_id", "customers": "customer_id", "regions": "region_id"}
        id_column = entity_columns.get(name, "order_id")
        agg = "count" if counting else aggregates[matched[0]] if matched else (
            "sum" if "revenue" in text or "order amount" in text or "refund amount" in text else None)
        metric_column = id_column if counting else amount
        metric_alias = ({"order_id": "order_count", "return_id": "return_count", "customer_id": "customer_count",
                         "region_id": "region_count"}[id_column] if counting else
                        "total_amount" if agg == "sum" else f"{agg}_{amount}")
        if not agg and not re.search(r"\b(?:orders?|returns?|customers?|regions?|dataset|table|view)\b", text):
            return Plan(None, {}, "Which dataset and metric should I use?")
        if dimension and not agg:
            return Plan(None, {}, "Which measure should I group by the requested dimension?")
        filters = category_filters(text)
        dates = date_periods(text)
        if len(dates) > 1:
            return Plan(None, {}, "Which period should I use for this analysis?")
        date_field = "return_date" if name == "returns" else "order_date"
        if dates:
            filters.extend(period_filters(date_field, dates[0]))

        tool = f"query_{name}"
        if tool in specs:
            arguments = {}
            if agg:
                arguments["metrics"] = [{"op": agg, "column": metric_column, "alias": metric_alias}]
            if dimension:
                arguments["group_by"] = [dimension]
            if filters:
                arguments["filters"] = filters
            if Draft202012Validator(specs[tool]).is_valid(arguments):
                return Plan(tool, arguments)
            return Plan(None, {}, "The selected dataset does not support those columns or filters.")
        if sql_schema := specs.get("run_readonly_sql"):
            if not agg:
                return Plan(None, {}, "Which metric should I query?")
            selection = f"{dimension}, " if dimension else ""
            where = sql_where(filters)
            group = f" GROUP BY {dimension}" if dimension else ""
            sql = f"SELECT {selection}{agg.upper()}({metric_column}) AS {metric_alias} FROM {ref}{where}{group}"
            if Draft202012Validator(sql_schema).is_valid({"sql": sql}):
                return Plan("run_readonly_sql", {"sql": sql})
        return Plan(None, {}, "Which workspace dataset or metric should I use?")

    @staticmethod
    def return_rate(specs, text) -> Plan:
        tool = "query_order_facts"
        if tool not in specs:
            return Plan(None, {}, "Which dataset contains both the order count and return flag?")
        fields = specs[tool].get("properties", {}).get("columns", {}).get("items", {}).get("enum", [])
        flag = next((name for name in ("returned_flag", "was_returned") if name in fields), None)
        if not flag:
            return Plan(None, {}, "Which field identifies an order that was returned?")
        grouping = re.search(r"\bby\s+(?:product\s+|customer\s+)?(category|region|segment)\b", text)
        group_by = grouping[1] if grouping else None
        filters = category_filters(text)
        base = {"metrics": [{"op": "avg", "column": flag, "alias": "return_rate"}]}
        if group_by:
            base["group_by"] = [group_by]
        if filters:
            base["filters"] = filters
        variants = [(period[0], {**base, "filters": [*filters, *period_filters("order_date", period)]})
                    for period in date_periods(text)]
        if len(variants) > 3:
            return Plan(None, {}, "Choose up to three periods to compare.")
        if len(variants) > 1:
            return Plan(tool, base, variants=tuple(variants))
        return Plan(tool, variants[0][1] if variants else base)
