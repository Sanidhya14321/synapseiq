import re
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, StringConstraints

from agent.gateway import ServiceError
from integrations.powerbi import build_project

Id = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]

router = APIRouter(prefix="/v1/chat")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ask(Body):
    thread_id: Id
    question: Text
    request_id: Id
    mode: Literal["typed", "sql", "auto"] = "auto"
    curator_opt_in: bool = False


class Approval(Body):
    thread_id: Id
    decision: Literal["approved", "declined", "resume"]


class Feedback(Body):
    thread_id: Id
    question_id: Id
    rating: Literal[-1, 0, 1]
    correction: Text | None = None


class Run(Body):
    run_id: Id
    correlation_id: Id


class ProposalDecision(Body):
    decision_id: Id
    correlation_id: Id
    action: Literal["approve", "reject", "rollback"]
    background: bool = False


def bearer(value: str | None) -> str:
    scheme, _, token = (value or "").partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 16384 or any(char.isspace() for char in token):
        raise ServiceError(401, "unauthorized", "A bearer credential is required.")
    return token


async def get_actor(request: Request, authorization: str | None, workspace: str):
    return await request.app.state.experience.gateway.actor(bearer(authorization), workspace)


@router.get("/workspaces")
async def workspaces(request: Request, authorization: Annotated[str | None, Header()] = None):
    return await request.app.state.experience.gateway.workspaces(bearer(authorization))


@router.post("/{workspace}/ask")
async def ask(
    workspace: str, body: Ask, request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_correlation_id: Annotated[str | None, Header()] = None,
):
    if x_correlation_id and not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", x_correlation_id):
        raise ServiceError(422, "invalid_correlation_id", "Use a valid correlation ID.")
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.ask(actor, **body.model_dump(), correlation_id=x_correlation_id)


@router.get("/{workspace}/pending")
async def pending(workspace: str, thread_id: Id, request: Request, authorization: Annotated[str | None, Header()] = None):
    actor = await get_actor(request, authorization, workspace)
    return {"pending": await request.app.state.experience.pending(actor, thread_id)}


@router.post("/{workspace}/approvals/{approval_id}")
async def decide(
    workspace: str, approval_id: Id, body: Approval, request: Request,
    authorization: Annotated[str | None, Header()] = None,
):
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.decide(actor, body.thread_id, approval_id, body.decision)


@router.post("/{workspace}/feedback")
async def feedback(workspace: str, body: Feedback, request: Request, authorization: Annotated[str | None, Header()] = None):
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.feedback(actor, **body.model_dump())


@router.get("/{workspace}/activity")
async def activity(
    workspace: str, request: Request, after: Annotated[int, Query(ge=0)] = 0,
    authorization: Annotated[str | None, Header()] = None,
):
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.activity(actor, after)


@router.get("/{workspace}/recommendations")
async def recommendations(workspace: str, request: Request, authorization: Annotated[str | None, Header()] = None):
    actor = await get_actor(request, authorization, workspace)
    return {"recommendations": await request.app.state.experience.recommendations(actor)}


@router.get("/{workspace}/admin/{collection}")
async def review(
    workspace: str, collection: Literal["proposals", "evaluations"], request: Request,
    authorization: Annotated[str | None, Header()] = None,
):
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.gateway.curate(actor, "GET", collection)


@router.post("/{workspace}/admin/runs")
async def run(workspace: str, body: Run, request: Request, authorization: Annotated[str | None, Header()] = None):
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.gateway.curate(actor, "POST", "runs", body.model_dump())


@router.post("/{workspace}/admin/proposals/{proposal_id}/decisions")
async def review_decision(
    workspace: str, proposal_id: Id, body: ProposalDecision, request: Request,
    authorization: Annotated[str | None, Header()] = None,
):
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.gateway.curate(
        actor, "POST", f"proposals/{proposal_id}/decisions", body.model_dump(),
    )


@router.get("/{workspace}/admin/operations/{operation_id}")
async def operation_status(
    workspace: str, operation_id: Id, request: Request, authorization: Annotated[str | None, Header()] = None,
):
    actor = await get_actor(request, authorization, workspace)
    return await request.app.state.experience.gateway.curate(actor, "GET", f"operations/{operation_id}")


@router.get("/{workspace}/reports/{question_id}")
async def report(
    workspace: str, question_id: Id, thread_id: Id, request: Request,
    authorization: Annotated[str | None, Header()] = None,
):
    actor = await get_actor(request, authorization, workspace)
    turn = await request.app.state.experience.turn(actor, thread_id, question_id)
    project = build_project(turn)
    return Response(project, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="synapseiq-{question_id}.zip"', "Cache-Control": "no-store",
    })
