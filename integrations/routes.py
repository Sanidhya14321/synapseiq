import os
from typing import Annotated

import httpx
from fastapi import Header, HTTPException
from pydantic import BaseModel, Field

from agent.contracts import ServiceError
from agent.gateway import ServiceError as GatewayError
from integrations.identity import EntraIdentity
from integrations.servicenow import ServiceNow


class ServiceNowDecision(BaseModel):
    sys_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


def install(app, experience):
    if not os.getenv("SYNAPSEIQ_SERVICENOW_INSTANCE"):
        return

    identity = EntraIdentity.configured()
    instance = os.environ["SYNAPSEIQ_SERVICENOW_INSTANCE"]
    token = os.environ["SYNAPSEIQ_SERVICENOW_TOKEN"]
    table = os.environ["SYNAPSEIQ_SERVICENOW_APPROVAL_TABLE"]

    @app.post("/api/servicenow/decision")
    async def servicenow(body: ServiceNowDecision, authorization: Annotated[str, Header()] = ""):
        scheme, _, assertion = authorization.partition(" ")
        if scheme.lower() != "bearer":
            raise HTTPException(401, "A delegated SynapseIQ access token is required.")
        try:
            actor, _ = await identity.authenticate(assertion)
            async with httpx.AsyncClient(timeout=15) as client:
                workspace, approval, decision, correlation = await ServiceNow(client, instance, token, table).decision(
                    body.sys_id, actor.id
                )
            gateway = experience().gateway
            scoped = await gateway.actor(actor.token, workspace)
            result = await gateway.approval(scoped, approval, correlation, "approved" if decision else "declined")
            return {"status": result.get("status", "recorded"), "approval_id": approval,
                    "workspace_id": workspace, "correlation_id": correlation}
        except (ServiceError, GatewayError) as exc:
            status = {"sign_in_required": 401, "forbidden": 403, "approval_unavailable": 409}.get(exc.code, 502)
            raise HTTPException(status, exc.code) from exc

    app.state.servicenow_decision = servicenow


class Publication(BaseModel):
    workspace_id: Annotated[str, Field(min_length=1, max_length=512)]
    correlation_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")]
    template: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")]
    title: Annotated[str, Field(min_length=1, max_length=110)]


def install_powerbi(app):
    """Outbound connector called only by the authorized delivery orchestrator."""
    import hashlib
    import json
    from uuid import UUID

    import aiosqlite
    from azure.identity.aio import DefaultAzureCredential

    from integrations.identity import EntraDeliveryIdentity
    from integrations.powerbi import PowerBI

    mapping_config = os.getenv("SYNAPSEIQ_POWERBI_MAPPINGS_JSON")
    if not mapping_config:
        return
    mappings = json.loads(mapping_config)
    identity = EntraDeliveryIdentity(os.environ["SYNAPSEIQ_ENTRA_TENANT"],
                                     os.environ["SYNAPSEIQ_CHANNEL_DELIVERY_AUDIENCE"],
                                     os.environ["SYNAPSEIQ_CHANNEL_DELIVERY_OID"])
    state = os.environ["SYNAPSEIQ_CHAT_STATE"]

    @app.post("/api/channels/powerbi/{publication_id}")
    async def publish_report(publication_id: UUID, body: Publication, authorization: Annotated[str, Header()] = ""):
        scheme, _, assertion = authorization.partition(" ")
        if scheme.lower() != "bearer":
            raise HTTPException(401, "A channel delivery token is required.")
        publication = str(publication_id)
        fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()

        async def delivery_claim(*, claim):
            async with aiosqlite.connect(state) as record:
                await record.execute("PRAGMA busy_timeout=5000")
                await record.execute("CREATE TABLE IF NOT EXISTS channel_delivery "
                                     "(publication TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)")
                if claim:
                    await record.execute("BEGIN IMMEDIATE")
                async with record.execute("SELECT fingerprint FROM channel_delivery WHERE publication=?",
                                          (publication,)) as cursor:
                    prior = await cursor.fetchone()
                if prior:
                    if prior[0] != fingerprint:
                        raise ServiceError("powerbi_publication_conflict")
                    return False
                if claim:
                    await record.execute("INSERT INTO channel_delivery VALUES (?, ?)", (publication, fingerprint))
                    await record.commit()
                return True

        async def reserve():
            return await delivery_claim(claim=True)

        try:
            actor = await identity.authenticate(assertion)
            await delivery_claim(claim=False)
            async with DefaultAzureCredential() as credential, httpx.AsyncClient(timeout=25) as client:
                async def get_token():
                    return (await credential.get_token("https://analysis.windows.net/powerbi/api/.default")).token

                transport = PowerBI(client, get_token, mappings)
                outcome = await transport.publish(body.workspace_id, body.template, publication, body.title,
                                                    reserve=reserve)
            return {**outcome, "workspace_id": body.workspace_id, "correlation_id": body.correlation_id, "actor": actor}
        except ServiceError as exc:
            status = {"sign_in_required": 401, "forbidden": 403, "powerbi_publication_conflict": 409}.get(exc.code, 502)
            raise HTTPException(status, exc.code) from exc
