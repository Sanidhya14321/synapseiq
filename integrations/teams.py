import os
from uuid import UUID

from microsoft_teams.api import Attachment, MessageActivityInput
from microsoft_teams.apps import App
from microsoft_teams.apps.http import FastAPIAdapter

from agent.contracts import ServiceError
from agent.gateway import ServiceError as GatewayError
from agent.graph import stable_id
from agent.verifier import safe
from integrations.identity import EntraIdentity
from ui.controller import Conversation
from ui.presentation import approval_text, error_text, event_text


def approval_card(card, *, external=False):
    return {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [{"type": "TextBlock", "text": approval_text(card), "wrap": True}],
        "actions": [
            {"type": "Action.Submit", "title": label, "data": {
                "approval_id": card["approval_id"], "workspace_id": card["workspace_id"],
                "decision": decision, "external": external,
            }} for label, decision in (("Approve", "approved"), ("Decline", "declined"), ("Check decision", "resume"))
            if not external or decision != "resume"
        ],
    }


def digest_card(record):
    count = record.get("catalog_events")
    statuses = record.get("proposal_statuses", {})
    accuracy = record.get("latest_accuracy")
    facts = [
        f"Workspace: {safe(record.get('workspace_id', ''))}",
        f"Run: {safe(record.get('source_run_id', ''))}",
    ]
    if count is not None:
        facts.append(f"Catalog activity: {safe(count)}")
    if statuses:
        facts.append("Proposals: " + ", ".join(f"{safe(key)} ({safe(value)})" for key, value in statuses.items()))
    if accuracy is not None:
        facts.append(f"Latest execution accuracy: {safe(accuracy)}")
    return {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard", "version": "1.4",
        "body": [
            {"type": "TextBlock", "text": "SynapseIQ insight digest", "weight": "Bolder", "wrap": True},
            {"type": "TextBlock", "text": "\n\n".join(facts), "wrap": True},
        ],
    }


def card_message(card):
    return MessageActivityInput().add_attachments(Attachment(
        content_type="application/vnd.microsoft.card.adaptive", content=card,
    ))


def install_teams(app, experience):
    if not os.getenv("SYNAPSEIQ_TEAMS_CONNECTION"):
        return None

    identity = EntraIdentity.configured()
    adapter = FastAPIAdapter(app=app)
    bot = App(
        http_server_adapter=adapter,
        messaging_endpoint="/api/teams/messages",
        client_id=os.environ["SYNAPSEIQ_TEAMS_CLIENT_ID"],
        client_secret=os.getenv("SYNAPSEIQ_TEAMS_CLIENT_SECRET"),
        tenant_id=identity.tenant,
    )
    flow = bot.add_oauth_flow(os.environ["SYNAPSEIQ_TEAMS_CONNECTION"])

    @bot.on_message
    async def message(ctx):
        activity = ctx.activity
        conversation = activity.conversation
        if not conversation or conversation.is_group or conversation.conversation_type != "personal":
            # Never surface scoped data in a shared Teams conversation.
            await ctx.send("Start a personal chat with SynapseIQ to access governed data.")
            return
        try:
            token = await flow.sign_in(ctx)
            if not token:
                return
            actor, _ = await identity.authenticate(token)
            if not activity.from_ or activity.from_.aad_object_id != actor.id or conversation.tenant_id != actor.tenant:
                raise ServiceError("sign_in_required")
            thread = f"teams:{conversation.id}"
            controller = Conversation(experience())
            payload = activity.value
            text = (activity.text or "").strip()
            if isinstance(payload, dict) and payload.get("approval_id"):
                approval = str(UUID(payload["approval_id"]))
                workspace = payload.get("workspace_id")
                decision = payload.get("decision")
                if not isinstance(workspace, str) or decision not in {"approved", "declined", "resume"}:
                    raise ServiceError("approval_unavailable")
                if payload.get("external") is True:
                    scoped = await controller.actor(actor, workspace)
                    record = await controller.gateway.approval(scoped, approval, stable_id(actor.id, approval))
                    correlation = record.get("correlation_id") or stable_id(actor.id, approval)
                    result = await controller.gateway.approval(scoped, approval, correlation, decision)
                    await ctx.send(f"Decision recorded: {safe(result['status'])}.")
                    return
                events = [await controller.decide(actor, thread, approval, decision, workspace)]
            elif text.startswith("/approval "):
                _, raw, *rest = text.split(maxsplit=2)
                approval = str(UUID(raw))
                scoped = await controller.actor(actor, rest[0] if rest else "")
                record = await controller.gateway.approval(scoped, approval, stable_id(actor.id, approval))
                if record.get("status") == "pending":
                    await ctx.send(card_message(approval_card(record, external=True)))
                else:
                    await ctx.send(approval_text(record))
                return
            elif text == "/workspaces":
                names = await controller.workspaces(actor)
                await ctx.send("\n\n".join(safe(name) for name in names) or "No workspaces are available.")
                return
            elif text == "/activity" or text.startswith("/activity "):
                recent = (await controller.activity(actor, text.partition(" ")[2].strip()))["events"][-10:]
                await ctx.send("\n\n".join(event_text(evt) for evt in recent) or "No recent activity is visible.")
                return
            elif text.startswith("/compare ") and activity.id:
                selection, _, question = text[9:].partition("|")
                if not question.strip():
                    raise ValueError("A comparison question is required")
                events = await controller.federation(actor, thread, question.strip(), activity.id, selection.split())
            elif text and activity.id:
                workspace = ""
                if text.startswith("/workspace "):
                    selection, _, text = text[11:].partition("|")
                    workspace, text = selection.strip(), text.strip()
                    if not workspace or not text:
                        raise ValueError("Specify a workspace and question")
                events = [await controller.ask(actor, thread, text, activity.id, workspace)]
            else:
                return
            for event in events:
                if event["kind"] == "approval":
                    await ctx.send(card_message(approval_card(event["approval"])))
                elif event["kind"] == "answer":
                    await ctx.send(event["text"][:9500])
        except (ServiceError, GatewayError) as exc:
            await ctx.send(error_text(exc))
        except (TypeError, ValueError):
            await ctx.send("Check the workspace, approval ID, and command arguments.")
    return bot
