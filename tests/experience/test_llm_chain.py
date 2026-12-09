"""Free-tier key chain: order, fallback on limits and failures, cooldown, and no retry on caller errors."""
import httpx
import pytest
from openai import APIStatusError, RateLimitError

from agent import llm_chain
from agent.llm_chain import ChainClient, providers, synapse_envs


def error(cls, status, headers=None):
    response = httpx.Response(status, headers=headers or {}, request=httpx.Request("POST", "https://x"))
    return cls("boom", response=response, body=None)


@pytest.fixture
def keys(monkeypatch):
    for name, value in {"GEMINI_API_KEY": "g1", "GEMINI_API_KEY_2": "g2", "GROQ_API_KEY": "q1", "GROQ_API_KEY_2": "q2"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(llm_chain, "COOLDOWNS", llm_chain._Cooldowns())


def fake(script, seen):
    class Client:
        def __init__(self, name):
            self.chat = type("C", (), {})()
            self.chat.completions = type("X", (), {"create": staticmethod(lambda **kw: step(name, kw))})()

    def step(name, kwargs):
        seen.append((name, kwargs["model"]))
        outcome = script.get(name, "ok")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    return lambda self, p: Client(p.name)


def test_order_and_free_tier_defaults(keys):
    chain = providers()
    assert [p.name for p in chain] == ["gemini-1", "gemini-2", "groq-1", "groq-2"]
    assert {p.model for p in chain} == {"gemini-3.5-flash-lite", "openai/gpt-oss-120b"}
    assert [env["SYNAPSE_LLM_PROVIDER"] for _, env in synapse_envs()] == ["custom", "custom", "groq", "groq"]


def test_falls_back_through_both_providers_and_cools_down(keys, monkeypatch):
    seen = []
    monkeypatch.setattr(ChainClient, "_client", fake({
        "gemini-1": error(RateLimitError, 429, {"retry-after": "30"}),
        "gemini-2": error(APIStatusError, 503), "groq-1": error(APIStatusError, 400)}, seen))
    client = ChainClient()
    assert client.chat.completions.create(model="x", messages=[]) == "ok" and client.last == "groq-2"
    assert [name for name, _ in seen] == ["gemini-1", "gemini-2", "groq-1", "groq-2"]
    seen.clear()
    client.chat.completions.create(model="x", messages=[])  # rate-limited and failing keys rest; groq-1 (400) doesn't
    assert [name for name, _ in seen] == ["groq-1", "groq-2"]


def test_a_bug_in_the_request_is_not_retried(keys, monkeypatch):
    seen = []
    monkeypatch.setattr(ChainClient, "_client", fake({"gemini-1": ValueError("bad")}, seen))
    with pytest.raises(ValueError):
        ChainClient().chat.completions.create(model="x", messages=[])
    assert len(seen) == 1


def test_planner_uses_the_chain_only_when_opted_in(keys, monkeypatch):
    from agent.planner import ChainPlanner, DemoPlanner, make_planner
    monkeypatch.delenv("SYNAPSEIQ_PLANNER", raising=False)
    monkeypatch.delenv("SYNAPSEIQ_DOTENV", raising=False)
    assert isinstance(make_planner(True), DemoPlanner)  # keys alone (Chainlit loads .env): stay deterministic
    monkeypatch.setenv("SYNAPSEIQ_DOTENV", "1")
    assert isinstance(make_planner(True), ChainPlanner)


@pytest.mark.asyncio
async def test_planner_falls_back_to_deterministic_when_every_key_fails(keys, monkeypatch):
    from agent.llm_chain import AsyncChainClient
    from agent.planner import ChainPlanner

    async def down(self, kwargs):
        raise error(RateLimitError, 429)
    monkeypatch.setattr(AsyncChainClient, "_create", down)
    tools = [{"name": "query_tickets", "description": "", "inputSchema": {"type": "object", "properties": {
        "metrics": {"type": "array"}, "group_by": {"type": "array", "items": {"enum": ["team"]}}}}}]
    plan = await ChainPlanner().plan("How many tickets per team", tools, {}, [], None)
    assert plan.tool == "query_tickets"


def test_dotenv_keys_only_when_enabled(tmp_path, monkeypatch):
    from agent import llm_chain
    for name in llm_chain.DOTENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text("GROQ_API_KEY='gsk-test'  # comment\nOTHER_SECRET=nope\nexport GEMINI_API_KEY=g1\n")
    monkeypatch.setattr(llm_chain, "DOTENV", env)
    monkeypatch.delenv("SYNAPSEIQ_DOTENV", raising=False)
    assert llm_chain.providers() == []  # tests and make dev never pick up .env
    monkeypatch.setenv("SYNAPSEIQ_DOTENV", "1")
    assert [(p.name, p.key) for p in llm_chain.providers()] == [("gemini-1", "g1"), ("groq-1", "gsk-test")]
    assert "OTHER_SECRET" not in llm_chain._dotenv()
    monkeypatch.setenv("GROQ_API_KEY", "from-shell")
    assert llm_chain.providers()[1].key == "from-shell"


def test_gemini_bad_key_400_rests_the_key():
    import httpx
    from openai import BadRequestError
    from agent.llm_chain import _should_fall_through
    request = httpx.Request("POST", "https://example.test")
    bad_key = BadRequestError("API key not valid. Please pass a valid API key.",
                              response=httpx.Response(400, request=request), body=None)
    bad_param = BadRequestError("tool_choice is not supported", response=httpx.Response(400, request=request), body=None)
    assert _should_fall_through(bad_key) == 600
    assert _should_fall_through(bad_param) == 0


def test_compact_tool_and_local_schema_check():
    from agent.planner import Plan, compact_tool, schema_problem
    col = lambda c, t: [{"type": "object", "properties": {"column": {"const": c}, "op": {"enum": ["eq", "gt"]},
                                                          "value": {"type": t}}}]
    tool = {"name": "query_orders", "description": "Orders.", "inputSchema": {"type": "object", "additionalProperties": False,
            "properties": {
                "columns": {"type": "array", "items": {"enum": ["region", "amount"]}},
                "group_by": {"type": "array", "items": {"enum": ["region", "amount"]}},
                "filters": {"type": "array", "items": {"oneOf": col("region", "string") + col("amount", "number")}},
                "metrics": {"type": "array", "items": {"oneOf": [
                    {"type": "object", "properties": {"op": {"enum": ["sum", "avg"]}, "column": {"const": "amount"}},
                     "required": ["op", "column"], "additionalProperties": False}]}}}}}
    small = compact_tool(tool)
    assert small["columns"] == {"region": "string", "amount": "number"} and small["numeric_columns"] == ["amount"]
    assert "inputSchema" not in small and compact_tool({"name": "run_readonly_sql", "inputSchema": {}})["name"]
    good = Plan("query_orders", {"metrics": [{"op": "sum", "column": "amount"}], "group_by": ["region"]})
    assert schema_problem(good, [tool]) is None
    assert "group_by" in schema_problem(Plan("query_orders", {"group_by": ["country"]}), [tool])
    assert "unknown tool" in schema_problem(Plan("query_nope", {}), [tool])
    assert schema_problem(Plan(None, {}, "Which?"), [tool]) is None
