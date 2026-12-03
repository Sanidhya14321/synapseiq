import json
from pathlib import Path

import pytest

from agent.config import Settings
from agent.contracts import Actor as ChannelActor
from agent.gateway import Actor, ServiceError
from agent.planner import DemoPlanner
from agent.runtime import open_experience
from integrations.teams import approval_card, digest_card
from ui.controller import Conversation, view

CASE = json.loads(Path(__file__).with_name("fixtures").joinpath("tools.json").read_text())


class FixtureGateway:
    curator_url = "http://fixture-curator"

    def __init__(self):
        self.names = ["prediction", "drift"]
        self.records = {}
        self.approvals = {}
        self.submissions = {}
        self.read_attempts = 0
        self.read_failures = 0

    async def workspaces(self, token):
        return {"actor": token, "workspaces": [{"id": key, "route_id": key}
                for key in (("retail", "warehouse") if token == "federated" else ("retail",))]}

    async def actor(self, token, workspace):
        if workspace not in {item["id"] for item in (await self.workspaces(token))["workspaces"]}:
            raise ServiceError(404, "workspace_unavailable", "Workspace is unavailable.")
        return Actor(token, token, workspace, workspace)

    async def discover(self, actor, correlation):
        schema = {"type": "object", "properties": {}, "additionalProperties": False}
        return [CASE[name] for name in self.names] + [
            {"name": "query_orders", "inputSchema": {"type": "object"}},
            {"name": "describe_orders", "inputSchema": schema},
            {"name": "query_customers", "inputSchema": {"type": "object"}},
            {"name": "get_job_status", "inputSchema": {"type": "object", "required": ["job_id"]}},
        ]

    async def glossary(self, actor, correlation):
        return {"definitions": []}

    async def execute(self, actor, name, inputs, correlation, execution):
        if name == "query_customers":
            raise ServiceError(403, "restricted_column", "Customer email access was blocked.")
        if name == "query_returns_nov":
            self.read_attempts += 1
            if self.read_attempts <= self.read_failures:
                raise ServiceError(503, "source_unavailable", "Source is unavailable.")
            return CASE["result"]
        if name == "query_orders":
            return {"rows": [{"order_count": 2 if actor.workspace_id == "retail" else 3}]}
        if name == "get_job_status":
            return {"status": "succeeded", "job_id": inputs["job_id"], "source_run_id": "fixture-drift",
                    "drift_score": 0.31, "drift_features": ["category"]}
        if name == "predict_return_risk" and "rows" in inputs:
            return {"model_id": "return_risk", "rows": [{"risk_probability": 0.78}]}
        if not inputs.get("approval_id"):
            approval_id = f"approval-{execution}"
            self.approvals.setdefault(approval_id, {"status": "pending", "requester": actor.id})
            raise ServiceError(409, "approval_required", "Review this action.", {
                **CASE["approval"], "approval_id": approval_id, "action": name,
            })
        approval_id = inputs["approval_id"]
        assert self.approvals[approval_id]["status"] == "approved"
        return self.submissions.setdefault(approval_id, {"job_id": "job-fixture", "status": "submitted"})

    async def approval(self, actor, approval_id, correlation, decision=None):
        record = self.approvals[approval_id]
        if decision:
            record["status"] = decision
        return record

    async def record(self, actor, kind, record_id, data, correlation):
        self.records[(actor.id, kind, record_id)] = data
        return {"id": record_id}

    async def events(self, actor, after):
        if "returns" in self.names:
            return {"events": [{"id": "catalog-fixture", "data": {"event_type": "dataset_published",
                    "dataset_id": "retail/returns_nov", "source_run_id": "fixture-run-01"}}]}
        return {"events": []}

    async def curate(self, actor, method, path, body=None):
        if path == "activity":
            return {"records": []}
        if actor.id != "reviewer":
            raise ServiceError(403, "forbidden", "Curator access denied.")
        if method == "POST":
            self.records["proposal"] = {"status": "published", "decision_id": body["decision_id"]}
            return {"id": "proposal-fixture", "data": self.records["proposal"]}
        if path == "proposals":
            return {"records": [{"id": "proposal-fixture", "data": self.records.get(
                "proposal", {"status": "pending", "type": "view"})}]}
        return {"records": [{"id": "evaluation-fixture", "data": {"stage": "candidate", "accuracy": 0.88}}]
                if "proposal" in self.records else []}


def setup(tmp_path):
    return Settings("http://fixture-backend", "http://fixture-curator", tmp_path / "agent.db", True), FixtureGateway()


@pytest.mark.asyncio
async def test_dynamic_catalog_grounding_feedback_and_restriction(tmp_path):
    settings, stub = setup(tmp_path)
    actor = await stub.actor("analyst", "retail")
    async with open_experience(settings, DemoPlanner(), stub) as app:
        channel = Conversation(app)
        user = ChannelActor("analyst", "analyst")
        missing = await channel.ask(user, "thread", "/tool query_returns_nov", "before", "retail")
        assert missing["status"] == "clarification"
        stub.names.append("returns")
        assert (await channel.activity(user, "retail"))["events"][0]["id"] == "catalog-fixture"
        turn = await app.ask(actor, "thread", "/tool query_returns_nov", "new", curator_opt_in=True)
        assert turn["status"] == "success"
        data = view(turn)
        assert "0.084" in data["text"] and data["charts"][0]["y"] == [0.05, 0.084]
        assert data["sql"] == [CASE["result"]["sql"]]
        assert data["question_id"] == turn["question_id"]
        await app.feedback(actor, "thread", turn["question_id"], -1, "Use the returns denominator.")
        await app.feedback(actor, "thread", turn["question_id"], -1, "Use the returns denominator.")
        assert sum(kind == "feedback" for owner, kind, key in stub.records) == 1
        denied = await app.ask(actor, "thread", "/tool query_customers", "restricted")
        assert denied["status"] == "denied" and denied["result"] is None


@pytest.mark.asyncio
async def test_approval_checkpoint_restart_replay_decline_and_job_status(tmp_path):
    settings, stub = setup(tmp_path)
    actor = await stub.actor("operator", "retail")
    async with open_experience(settings, DemoPlanner(), stub) as app:
        initial = await app.ask(actor, "thread", "/tool check_drift_return_risk", "approval1")
        assert initial["status"] == "approval_required"
        assert not stub.submissions
        assert "360 seconds" in approval_card(view(initial)["approval"])["body"][0]["text"]
    async with open_experience(settings, DemoPlanner(), stub) as app:
        approval_id = initial["approval"]["approval_id"]
        assert (await app.pending(actor, "thread"))[0]["question_id"] == initial["question_id"]
        with pytest.raises(ServiceError, match="unavailable"):
            await app.decide(Actor("other", "other", "retail"), "thread", approval_id, "approved")
        approval = await app.decide(actor, "thread", approval_id, "approved")
        assert approval == await app.decide(actor, "thread", approval_id, "approved")
        job_id = approval["result"]["job_id"]
        job = await app.ask(actor, "thread", f"job status {job_id}", "status")
        assert "0.31" in view(job)["text"]
        other = await app.ask(actor, "thread", "/tool check_drift_return_risk", "approval2")
        declined = await app.decide(actor, "thread", other["approval"]["approval_id"], "declined")
        assert declined["status"] == "declined"
        assert len(stub.submissions) == 1


@pytest.mark.asyncio
async def test_retries_scoring_and_federation(tmp_path):
    settings, stub = setup(tmp_path)
    stub.names.append("returns")
    stub.read_failures = 5
    actor = await stub.actor("federated", "retail")
    async with open_experience(settings, DemoPlanner(), stub) as app:
        failure = await app.ask(actor, "thread", "/tool query_returns_nov", "retry")
        assert failure["attempts"] == stub.read_attempts == 3 and failure["status"] == "error"
        assert failure["failure_code"] == "source_unavailable"
        prediction = await app.ask(actor, "thread", "Predict return risk for an order amount of 25", "score")
        assert "0.78" in view(prediction)["text"]
        results = await Conversation(app).federation(ChannelActor(actor.id, actor.token), "thread",
                  "Count orders", "federation", ["retail", "warehouse"])
        assert [row["workspace_id"] for row in results] == ["retail", "warehouse"]
        assert "**2**" in results[0]["text"] and "**3**" in results[1]["text"]


@pytest.mark.asyncio
async def test_administrator_review_sees_recorded_evaluation(tmp_path):
    settings, stub = setup(tmp_path)
    async with open_experience(settings, DemoPlanner(), stub) as app:
        controller = Conversation(app)
        reviewer = ChannelActor("reviewer", "reviewer")
        outsider = ChannelActor("analyst", "analyst")
        with pytest.raises(ServiceError, match="denied"):
            await controller.admin(outsider, "proposals", workspace_id="retail")
        proposals = await controller.admin(reviewer, "proposals", workspace_id="retail")
        assert proposals["records"][0]["data"]["status"] == "pending"
        result = await controller.admin(reviewer, "approve", workspace_id="retail",
                                        proposal_id="proposal-fixture", decision_id="fixture-decision",
                                        correlation_id="fixture-review")
        assert result["data"]["status"] == "published"
        history = await controller.admin(reviewer, "evaluations", workspace_id="retail")
        assert history["records"][0]["data"]["accuracy"] == 0.88
        summary = digest_card({"workspace_id": "retail", "catalog_events": 1, "latest_accuracy": 0.88})
        assert "0.88" in summary["body"][1]["text"]


@pytest.mark.asyncio
async def test_question_record_retries_without_reexecuting_the_tool(tmp_path):
    settings, fixture = setup(tmp_path)
    fixture.names.append("returns")
    actor = await fixture.actor("analyst", "retail")
    record = fixture.record
    sent = []

    async def interrupted_write(actor, kind, key, data, correlation):
        sent.append(dict(data))
        result = await record(actor, kind, key, data, correlation)
        if len(sent) == 1:
            raise ServiceError(503, "service_unavailable", "The acknowledgement was lost.")
        return result

    fixture.record = interrupted_write
    async with open_experience(settings, DemoPlanner(), fixture) as app:
        with pytest.raises(ServiceError, match="acknowledgement"):
            await app.ask(actor, "thread", "/tool query_returns_nov", "record-retry")
    async with open_experience(settings, DemoPlanner(), fixture) as app:
        turn = await app.ask(actor, "thread", "/tool query_returns_nov", "record-retry")
        assert turn["status"] == "success"
    assert fixture.read_attempts == 1 and len(sent) == 2 and sent[0] == sent[1]


@pytest.mark.asyncio
async def test_fixture_joins_use_fixed_relationships_and_grain():
    planner = DemoPlanner()
    tools = [{"name": "run_readonly_sql", "inputSchema": {"type": "object"}}]
    grouped = await planner.plan("Average order amount per customer segment", tools, {}, [], None)
    assert grouped.tool == "run_readonly_sql"
    assert "JOIN curated.customers AS c ON o.customer_id = c.customer_id" in grouped.arguments["sql"]
    assert "AVG(o.order_amount)" in grouped.arguments["sql"]
    assert "GROUP BY c.segment" in grouped.arguments["sql"]
    returned = await planner.plan("Count returned orders by country in May 2025", tools, {}, [], None)
    sql = returned.arguments["sql"]
    assert "COUNT(DISTINCT o.order_id)" in sql
    assert "JOIN curated.regions" in sql and "JOIN curated.returns" in sql
    assert "r.return_date >= '2025-05-01'" in sql
