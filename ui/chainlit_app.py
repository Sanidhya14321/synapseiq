import asyncio
import json
import logging
from html import escape
from uuid import UUID, uuid4, uuid5

import chainlit as cl
import plotly.graph_objects as go

from agent.contracts import ServiceError as IdentityError
from agent.gateway import ServiceError
from agent.graph import stable_id
from agent.verifier import safe
from ui.auth import actor_from_session, fixture_mode, register
from ui.controller import Conversation
from ui.presentation import approval_text, error_text, event_key, event_text

log = logging.getLogger(__name__)
register()

REVIEW_NAMESPACE = UUID("0dae26db-2881-4865-8fb8-cf48250833af")


def runtime():
    from ui.serve import experience
    return Conversation(experience())


def thread_id():
    return cl.user_session.get("synapse_thread")


def selected_workspace():
    return cl.user_session.get("workspace") or ""


def action(name, label, payload):
    return cl.Action(name=name, label=label, payload=payload)


async def show_event(event, streaming=None):
    if event["kind"] == "progress":
        if streaming:
            await streaming.stream_token(event["text"] + "\n\n")
        return

    if event["kind"] == "approval":
        card = event["approval"]
        payload = {"approval_id": card["approval_id"], "workspace_id": card["workspace_id"]}
        await cl.Message(content=approval_text(card), actions=[
            action("approve_execution", "Approve", payload),
            action("decline_execution", "Decline", payload),
            action("resume_execution", "Check decision", payload),
        ]).send()
        return

    msg = cl.Message(content="")
    for segment in event["text"].split("\n\n"):
        await msg.stream_token(segment + "\n\n")
    elements = []
    for index, sql in enumerate(event.get("sql", []), 1):
        elements.append(cl.Text(name=f"SQL {index}", content=sql, display="side", language="sql"))
    for index, chart in enumerate(event.get("charts", []), 1):
        plot = go.Figure(go.Bar(x=[escape(value) for value in chart["x"]], y=chart["y"], marker_color="#22B8A2"))
        plot.update_layout(template="plotly_dark", xaxis_title=escape(chart["x_label"]),
                           yaxis_title=escape(chart["y_label"]), height=325, margin={"l": 65, "r": 24, "t": 18, "b": 60})
        elements.append(cl.Plotly(name=f"Result chart {index}", figure=plot, display="inline"))
    msg.elements = elements
    if event.get("feedback_available"):
        data = {"question_id": event["question_id"], "workspace_id": event["workspace_id"]}
        msg.actions = [
            action("feedback_up", "Helpful", data),
            action("feedback_down", "Needs work", data),
            action("feedback_correct", "Correct this", data),
        ]
        if event.get("report_available"):
            msg.actions.append(action("powerbi_project", "Power BI project", data))
    await msg.send()


async def show_activity(actor, *, initial=False, manual=False):
    after = cl.user_session.get("catalog_cursor") or 0
    activity = await runtime().activity(actor, selected_workspace(), 0 if manual else after)
    known = cl.user_session.get("activity_ids", set())
    events = [(event_key(evt), evt) for evt in activity["events"]]
    fresh = [evt for key, evt in events if key and key not in known]
    cl.user_session.set("activity_ids", (known | {key for key, _ in events if key}) if len(known) < 1000
                        else {key for key, _ in events if key})
    cl.user_session.set("catalog_cursor", max(after, activity["next_after"]))
    displayed = [evt for _, evt in events][-10:] if initial or manual else fresh
    if displayed:
        await cl.Message(author="Activity", content="\n".join("- " + event_text(evt) for evt in displayed)).send()
    elif manual:
        await cl.Message(author="Activity", content="No recent activity is visible.").send()


async def poll_activity():
    actor = actor_from_session()
    changed = asyncio.Event()
    selected, watcher = None, None
    try:
        while True:
            current = selected_workspace()
            if current != selected or not watcher or watcher.done():
                if watcher:
                    if watcher.done() and not watcher.cancelled():
                        # Pull the error without logging backend payload or credentials.
                        watcher.exception()
                    watcher.cancel()
                try:
                    controller = runtime()
                    scoped = await controller.actor(actor, current)
                    watcher = asyncio.create_task(controller.gateway.watch_tools(scoped, changed))
                    selected = current
                except ServiceError:
                    watcher = None
            try:
                await asyncio.wait_for(changed.wait(), timeout=5)
            except TimeoutError:
                pass
            changed.clear()
            try:
                actor = actor_from_session()
                await show_activity(actor)
            except (ServiceError, IdentityError) as exc:
                if exc.code in {"sign_in_required", "unauthorized"}:
                    return
            except Exception as exc:  # noqa: BLE001
                log.warning("Activity refresh failed (%s)", type(exc).__name__)
    finally:
        if watcher:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)


@cl.set_starters
async def starters():
    return [
        cl.Starter(label="Discover datasets", message="/catalog"),
        cl.Starter(label="Explore returns", message="Describe the November returns dataset"),
        cl.Starter(label="Check drift", message="Check drift for the return-risk model"),
        cl.Starter(label="Recent activity", message="/activity"),
    ]


@cl.on_chat_start
async def start():
    cl.user_session.set("synapse_thread", str(uuid4()))
    message = f"Conversation recovery code: `{thread_id()}`. Use `/resume <code>` to recover a pending action."
    if fixture_mode():
        message = "**Synthetic data mode**\n\n" + message
    try:
        actor = actor_from_session()
        local = await runtime().workspace_list(actor)
        actions = [action("browse_catalog", "Explore catalog", {}), action("browse_activity", "Recent activity", {})]
        reviewed = next((item["id"] for item in local
                         if set(item.get("roles", ())) & {"reviewer", "approver", "curator"}), None)
        if reviewed:
            actions.append(action("browse_curator", "Curator review", {"workspace_id": reviewed}))
        await cl.Message(content=message, actions=actions).send()
        await show_activity(actor, initial=True)
        cl.user_session.set("activity_task", asyncio.create_task(poll_activity()))
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=message + "\n\n" + error_text(exc)).send()


@cl.on_chat_end
async def end():
    if task := cl.user_session.get("activity_task"):
        task.cancel()


@cl.on_message
async def on_message(message: cl.Message):
    try:
        actor = actor_from_session()
        command = message.content.strip()
        if command.startswith("/resume "):
            code = str(UUID(command.split(maxsplit=1)[1]))
            restored = []
            for workspace in await runtime().workspaces(actor):
                if event := await runtime().recover(actor, code, workspace):
                    restored.append(event)
            if not restored:
                await cl.Message(content="No saved conversation was found for this code.").send()
                return
            cl.user_session.set("synapse_thread", code)
            for event in restored:
                await show_event(event)
            return
        if command == "/workspace" or command.startswith("/workspace "):
            requested = command.partition(" ")[2].strip()
            if requested:
                scoped = await runtime().actor(actor, requested)
                cl.user_session.set("workspace", scoped.workspace_id)
                cl.user_session.set("activity_ids", set())
                cl.user_session.set("catalog_cursor", 0)
                await cl.Message(content=f"Workspace: **{safe(scoped.workspace_id)}**").send()
            else:
                workspaces = await runtime().workspaces(actor)
                await cl.Message(content="**Available workspaces**\n\n" + "\n".join(
                    f"- {safe(workspace)}" for workspace in workspaces)).send()
            return
        if command.startswith("/compare "):
            source, _, question = command[9:].partition("|")
            if not question.strip():
                raise ValueError("A question is required")
            for event in await runtime().federation(actor, thread_id(), question.strip(), message.id, source.split(),
                                                    curator_opt_in=bool(cl.user_session.get("curator_opt_in"))):
                await show_event(event)
            return
        if command in {"/contribute on", "/contribute off"}:
            cl.user_session.set("curator_opt_in", command.endswith("on"))
            await cl.Message(content="Curator contribution " + ("enabled." if command.endswith("on") else "disabled.")).send()
            return
        if command in {"/digest", "/anomaly"}:
            scoped = await runtime().actor(actor, selected_workspace())
            key = stable_id(scoped.id, thread_id(), message.id)
            summary = await runtime().admin(actor, command[1:], workspace_id=scoped.workspace_id,
                                            run_id=key, correlation_id=key)
            from integrations.teams import digest_card
            detail = digest_card(summary)["body"][1]["text"] if command == "/digest" else "\n".join(
                f"- {safe(row['rule_id'])}: {safe(row['observed'])} · threshold {safe(row['threshold'])}"
                for row in summary.get("observations", []))
            await cl.Message(content=detail or "No observations were returned.").send()
            return
        if command.startswith("/approval "):
            approval = str(UUID(command.partition(" ")[2].strip()))
            scoped = await runtime().actor(actor, selected_workspace())
            card = await runtime().gateway.approval(scoped, approval, stable_id(scoped.id, approval))
            payload = {"approval_id": approval, "workspace_id": scoped.workspace_id}
            buttons = [action("external_approve", "Approve", payload), action("external_decline", "Decline", payload)]
            await cl.Message(content=approval_text(card), actions=buttons if card["status"] == "pending" else []).send()
            return
        if command == "/activity":
            await show_activity(actor, manual=True)
            return
        if command.startswith("/admin"):
            _, _, workspace = command.partition(" ")
            await show_admin(actor, workspace.strip())
            return
        status = await cl.Message(content="Checking the workspace catalog…").send()
        try:
            event = await runtime().ask(actor, thread_id(), command, message.id, selected_workspace(),
                                        curator_opt_in=bool(cl.user_session.get("curator_opt_in")))
        finally:
            await status.remove()
        await show_event(event)
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()
    except ValueError:
        await cl.Message(content="Check the command and its arguments.").send()
    except Exception as exc:  # noqa: BLE001
        log.warning("Analyst request failed (%s)", type(exc).__name__)
        await cl.Message(content="The request stopped before completion. Try again to recover the conversation.").send()


@cl.action_callback("approve_execution")
@cl.action_callback("decline_execution")
@cl.action_callback("resume_execution")
async def decide(clicked: cl.Action):
    try:
        decision = {"approve_execution": "approved", "decline_execution": "declined",
                    "resume_execution": "resume"}[clicked.name]
        event = await runtime().decide(
            actor_from_session(), thread_id(), clicked.payload["approval_id"], decision, clicked.payload["workspace_id"]
        )
        await show_event(event)
        await clicked.remove()
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()
    except Exception as exc:  # noqa: BLE001
        log.warning("Approval continuation paused (%s)", type(exc).__name__)
        await cl.Message(content="The action status could not be confirmed. Retry the same decision to recover it.").send()


@cl.action_callback("feedback_up")
@cl.action_callback("feedback_down")
@cl.action_callback("feedback_correct")
async def feedback(clicked: cl.Action):
    try:
        question_id = clicked.payload["question_id"]
        correction = ""
        if clicked.name == "feedback_correct":
            response = await cl.AskUserMessage(content="What should this answer be corrected to?", timeout=90).send()
            if not response or not response.get("output", "").strip():
                return
            correction = response["output"].strip()
        rating = 1 if clicked.name == "feedback_up" else -1
        await runtime().feedback(actor_from_session(), thread_id(), question_id, rating, correction,
                                 clicked.payload["workspace_id"])
        await clicked.remove()
        await cl.Message(content="Feedback recorded.").send()
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()


def records(payload):
    return payload if isinstance(payload, list) else payload.get("records", [])


async def show_admin(actor, workspace):
    authorized = await runtime().workspaces(actor)
    if not workspace:
        text = "**Curator review**\n\nChoose a workspace with `/admin <workspace>`.\n\n" + "\n".join(
            "- " + safe(workspace_id) for workspace_id in authorized
        )
        await cl.Message(content=text).send()
        return
    if workspace not in authorized:
        raise ServiceError("forbidden")
    proposals, history = await asyncio.gather(
        runtime().admin(actor, "proposals", workspace_id=workspace),
        runtime().admin(actor, "evaluations", workspace_id=workspace),
    )
    await cl.Message(content=f"**Curator · {safe(workspace)}**",
                     actions=[action("curator_run", "Run Curator", {"workspace_id": workspace, "request_id": str(uuid4())})]).send()
    for row in records(proposals)[:20]:
        data = row.get("data", row)
        status = data.get("status", "pending")
        payload = {"proposal_id": row["id"], "workspace_id": workspace, "version": row.get("version"),
                   "decision_epoch": data.get("decision_id") or row.get("version")}
        operations = {
            "pending": [("approve", "Approve proposal"), ("reject", "Reject proposal")],
            "approved": [("approve", "Resume baseline evaluation")],
            "published": [("rollback", "Roll back version")],
            "publishing": [("approve", "Resume publication")],
            "evaluating": [("approve", "Resume evaluation")],
                               "rolling_back": [(("approve" if data.get("rollback_reason") == "evaluation_regression" else "rollback"), "Resume rollback")],
            "rollback_evaluating": [(("approve" if data.get("rollback_reason") == "evaluation_regression" else "rollback"), "Resume rollback evaluation")],
        }.get(status, [])
        details = ["**" + safe(data.get("title") or data.get("type") or data.get("proposal_type") or row["id"]) + "**",
                   safe(data.get("summary") or data.get("rationale") or data.get("cluster_summary") or ""),
                   f"Status: {safe(status)} · Record version: {safe(row.get('version', ''))}"]
        body = data.get("definition") or data.get("change") or data.get("body") or data.get("proposal_body") or data.get("spec")
        elements = [cl.Text(name="Review details", display="side", content=json.dumps(body, indent=2))] if body else []
        await cl.Message(content="\n\n".join(details), elements=elements, actions=[
            action("curator_decision", label, {**payload, "operation": operation,
                                                "resume_id": data.get("decision_id") if status in
                                                {"approved", "publishing", "evaluating", "rolling_back", "rollback_evaluating"} else None})
            for operation, label in operations
        ]).send()
    evaluations = sorted(records(history), key=lambda row: str(row.get("data", row).get("measured_at")
                                                                or row.get("created_at", "")))
    samples = [row.get("data", row) for row in evaluations
               if type(row.get("data", row).get("accuracy")) in {int, float}]
    if samples:
        ids = [str(row.get("evaluation_id") or row.get("run_id") or row.get("run_date") or index)
               for index, row in enumerate(samples, 1)]
        plot = go.Figure(go.Scatter(x=list(range(1, len(samples) + 1)), y=[row["accuracy"] for row in samples],
                                    mode="lines+markers", text=list(map(escape, ids)), line_color="#22B8A2"))
        plot.update_layout(template="plotly_dark", xaxis_title="Evaluation run", yaxis_title="Execution accuracy",
                           yaxis_tickformat=".0%", yaxis_range=[0, 1])
        summary = "\n".join(
            f"- {safe(str(row.get('stage', row.get('phase', 'Evaluation'))).title())} · {row['accuracy']:.1%} · {safe(run)}"
            for row, run in zip(samples[-10:], ids[-10:])
        )
        latest = samples[-1]
        elements = [cl.Plotly(name="Accuracy trend", figure=plot, display="inline")]
        if latest.get("cases"):
            elements.append(cl.Text(name="Latest evaluation cases", display="side",
                                    content=json.dumps(latest["cases"], indent=2)))
        await cl.Message(content="**Evaluation history**\n\n" + summary, elements=elements).send()
    else:
        await cl.Message(content="No measured evaluations are available for this workspace.").send()


@cl.action_callback("curator_decision")
async def curator_decision(clicked: cl.Action):
    try:
        actor = actor_from_session()
        data = clicked.payload
        operation = data["operation"]
        if operation not in {"approve", "reject", "rollback"}:
            raise ServiceError("operation_unavailable")
        key = "|".join(str(data.get(field, "")) for field in
                       ("workspace_id", "proposal_id", "decision_epoch", "operation"))
        decision = data.get("resume_id") or str(uuid5(REVIEW_NAMESPACE, f"{actor.id}|{key}"))
        outcome = await runtime().admin(actor, operation, workspace_id=data["workspace_id"],
                                        proposal_id=data["proposal_id"], decision_id=decision, correlation_id=decision)
        await clicked.remove()
        await show_review_outcome(actor, data["workspace_id"], outcome)
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()


@cl.action_callback("powerbi_project")
async def powerbi_project(clicked: cl.Action):
    try:
        controller = runtime()
        actor = await controller.actor(actor_from_session(), clicked.payload["workspace_id"])
        question = clicked.payload["question_id"]
        turn = await controller.experience.turn(actor, thread_id(), question)
        from integrations.powerbi import build_project
        project = build_project(turn)
        await cl.Message(content="Open the project in Power BI Desktop and select Refresh.",
                         elements=[cl.File(name=f"synapseiq-{question}.zip", content=project,
                                           display="inline", mime="application/zip")]).send()
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()


@cl.action_callback("external_approve")
@cl.action_callback("external_decline")
async def external_decision(clicked: cl.Action):
    try:
        controller = runtime()
        actor = await controller.actor(actor_from_session(), clicked.payload["workspace_id"])
        approval = clicked.payload["approval_id"]
        chosen = "approved" if clicked.name == "external_approve" else "declined"
        record = await controller.gateway.approval(actor, approval, stable_id(actor.id, approval))
        correlation = record.get("correlation_id") or stable_id(actor.id, approval)
        result = await controller.gateway.approval(actor, approval, correlation, chosen)
        await clicked.remove()
        await cl.Message(content=f"Decision recorded: **{safe(result['status'])}**. The requester can check the decision.").send()
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()


async def show_review_outcome(actor, workspace, outcome):
    details = outcome.get("data") or {}
    operation = outcome.get("operation_id") or details.get("operation_id")
    status = outcome.get("status") or details.get("status")
    if status in {"pending", "queued", "running"} and operation:
        await cl.Message(content=f"Curator operation **{safe(status)}** · {safe(operation)}", actions=[
            action("curator_status", "Check operation", {"workspace_id": workspace, "operation_id": operation})
        ]).send()
        return
    if status in {"failed", "error"}:
        await cl.Message(content="The Curator operation failed. Open the workspace review for the latest status.").send()
        return
    await show_admin(actor, workspace)


@cl.action_callback("curator_run")
@cl.action_callback("curator_status")
async def curator_operation(clicked: cl.Action):
    try:
        actor = actor_from_session()
        data = clicked.payload
        workspace = data["workspace_id"]
        if clicked.name == "curator_status":
            run = str(UUID(data["operation_id"]))
            outcome = await runtime().admin(actor, "operation", workspace_id=workspace, operation_id=run)
        else:
            run = str(UUID(data["request_id"]))
            outcome = await runtime().admin(actor, "run", workspace_id=workspace, run_id=run, correlation_id=run)
        await clicked.remove()
        await show_review_outcome(actor, workspace, outcome)
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()


@cl.action_callback("browse_catalog")
@cl.action_callback("browse_activity")
@cl.action_callback("browse_curator")
async def browse(clicked: cl.Action):
    try:
        actor = actor_from_session()
        if clicked.name == "browse_catalog":
            await show_event(await runtime().ask(actor, thread_id(), "/catalog", clicked.id, selected_workspace()))
        elif clicked.name == "browse_activity":
            await show_activity(actor, manual=True)
        else:
            await show_admin(actor, clicked.payload["workspace_id"])
    except (ServiceError, IdentityError) as exc:
        await cl.Message(content=error_text(exc)).send()
