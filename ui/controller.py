import asyncio

from agent.gateway import ServiceError
from agent.graph import stable_id
from agent.verifier import describe_results, safe


def view(turn: dict) -> dict:
    if turn["status"] == "approval_required":
        return {"kind": "approval", "approval": {
            "workspace_id": turn["workspace_id"], "tool": turn["tool"],
            "correlation_id": turn["correlation_id"], **turn["approval"],
        }}
    data = turn.get("result") or {}
    text, charts = describe_results([data]) if data and turn["status"] == "success" else (safe(turn["answer"]), [])
    sql = data.get("sql_statements") or ([data["sql"]] if data.get("sql") else [])
    return {"kind": "answer", "text": text, "charts": charts,
            "sql": sql if turn["status"] == "success" else [],
            "workspace_id": turn["workspace_id"], "status": turn["status"],
            "question_id": turn["question_id"], "feedback_available": bool(turn.get("tool")),
            "report_available": turn["status"] == "success" and bool(data.get("rows"))}


class Conversation:
    def __init__(self, experience):
        self.experience = experience
        self.gateway = experience.gateway

    async def workspace_list(self, user):
        return (await self.gateway.workspaces(user.token)).get("workspaces", [])

    async def workspaces(self, user):
        return [item["id"] for item in await self.workspace_list(user)]

    async def actor(self, user, workspace=""):
        if not workspace:
            allowed = await self.workspace_list(user)
            if not allowed:
                raise ServiceError(403, "forbidden", "No workspaces are available.")
            workspace = allowed[0]["id"]
        return await self.gateway.actor(user.token, workspace)

    async def ask(self, user, thread, query, request_id, workspace="", *, curator_opt_in=False):
        actor = await self.actor(user, workspace)
        if query == "/catalog":
            tools = await self.gateway.discover(actor, stable_id(actor.id, thread, request_id))
            lines = [f"- `{tool['name']}` · {safe(tool.get('description', ''))}" for tool in tools[:80]]
            return {"kind": "answer", "text": f"**Catalog · {safe(actor.workspace_id)}**\n\n"
                    + ("\n".join(lines) or "No tools are available."), "status": "catalog"}
        result = await self.experience.ask(actor, thread, query, request_id, curator_opt_in=curator_opt_in)
        return view(result)

    async def federation(self, user, thread, question, request_id, workspaces, *, curator_opt_in=False):
        if len(workspaces) < 2 or len(workspaces) > 4 or len(set(workspaces)) != len(workspaces):
            raise ServiceError(422, "workspace_required", "Provide two to four distinct workspace IDs.")
        authorized = [await self.actor(user, workspace) for workspace in workspaces]
        if len({actor.workspace_id for actor in authorized}) != len(authorized):
            raise ServiceError(422, "workspace_required", "Provide distinct workspaces.")
        correlation = stable_id(user.id, thread, request_id)
        # Scope each read independently. No implicit joins, materialization or side effects.
        results = await asyncio.gather(*(
            self.experience.ask(actor, thread, question, request_id, mode="federated",
                                curator_opt_in=curator_opt_in, correlation_id=correlation)
            for actor in authorized
        ))
        return [view(result) for result in results]

    async def recover(self, user, thread, workspace=""):
        actor = await self.actor(user, workspace)
        turn = await self.experience.recover(actor, thread)
        return view(turn) if turn else None

    async def decide(self, user, thread, approval, decision, workspace):
        actor = await self.actor(user, workspace)
        return view(await self.experience.decide(actor, thread, approval, decision))

    async def feedback(self, user, thread, question, rating, correction, workspace):
        actor = await self.actor(user, workspace)
        return await self.experience.feedback(actor, thread, question, rating, correction)

    async def activity(self, user, workspace="", after=0):
        actor = await self.actor(user, workspace)
        out = await self.experience.activity(actor, after)
        return {"events": [*out["catalog"].get("events", []), *out["curator"].get("records", [])],
                "next_after": out["catalog"].get("next_after", after)}

    async def admin(self, user, operation, **data):
        actor = await self.actor(user, data.pop("workspace_id"))
        if operation in {"proposals", "evaluations", "activity"}:
            return await self.gateway.curate(actor, "GET", operation)
        if operation == "operation":
            return await self.gateway.curate(actor, "GET", f"operations/{data['operation_id']}")
        if operation == "run":
            return await self.gateway.curate(actor, "POST", "runs", data)
        if operation in {"approve", "reject", "rollback"}:
            return await self.gateway.curate(actor, "POST", f"proposals/{data['proposal_id']}/decisions", {
                "decision_id": data["decision_id"], "action": operation, "correlation_id": data["correlation_id"],
            })
        if operation in {"digest", "anomaly"}:
            return await self.gateway.curate(actor, "POST", "schedule", {**data, "workflow": operation})
        raise ServiceError(422, "operation_unavailable", "Unknown operation.")
