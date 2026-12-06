import hmac
import os
import time
from secrets import token_urlsafe

import chainlit as cl
from chainlit.auth.cookie import get_token_from_cookies
from chainlit.auth.jwt import decode_jwt
from chainlit.oauth_providers import AzureADOAuthProvider, providers
from fastapi import HTTPException
from jwt import InvalidTokenError

from agent.contracts import Actor, ServiceError
from integrations.identity import EntraIdentity

DEMO_ROLES = {"analyst", "south", "operator", "reviewer", "steward", "federated"}


def fixture_mode():
    return os.getenv("SYNAPSEIQ_UI_AUTH", "entra") == "fixture"


def register():
    if fixture_mode():
        password = os.environ.get("SYNAPSEIQ_FIXTURE_UI_PASSWORD")
        if not password:
            raise RuntimeError("Set SYNAPSEIQ_FIXTURE_UI_PASSWORD for the synthetic demo.")

        @cl.password_auth_callback
        async def demo_auth(username, entered):
            if username in DEMO_ROLES and hmac.compare_digest(password, entered):
                return cl.User(identifier=f"dev-{username}", display_name=username.title(), metadata={"demo": True})
        return

    identity = EntraIdentity.configured()

    class SynapseEntraProvider(AzureADOAuthProvider):
        authorize_url = f"https://login.microsoftonline.com/{identity.tenant}/oauth2/v2.0/authorize"
        token_url = f"https://login.microsoftonline.com/{identity.tenant}/oauth2/v2.0/token"

        async def get_token(self, code, url):
            return (await self.get_raw_token_response(code, url))["access_token"]

        async def get_user_info(self, token):
            try:
                actor, expires = await identity.authenticate(token)
            except ServiceError as exc:
                raise HTTPException(status_code=401, detail="Entra sign-in failed.") from exc
            return {"expires": expires}, cl.User(identifier=actor.id)

    provider = SynapseEntraProvider()
    if not provider.is_configured() or not os.getenv("OAUTH_AZURE_AD_SCOPES"):
        raise RuntimeError("Configure the Entra OAuth client and its SynapseIQ API delegated scope.")
    providers[:] = [provider]

    @cl.oauth_callback
    async def entra_auth(provider_id, token, raw_user_data, default_app_user, id_token=None):
        if provider_id != provider.id:
            return None
        now = time.time()
        for ref, (_, expires) in list(tokens.items()):
            if expires <= now:
                del tokens[ref]
        ref = token_urlsafe(32)
        tokens[ref] = (Actor(default_app_user.identifier, token, identity.tenant), raw_user_data["expires"])
        return cl.User(identifier=default_app_user.identifier, metadata={"connection_ref": ref})

    @cl.on_logout
    async def end_connection(request, response):
        if token := get_token_from_cookies(request.cookies):
            try:
                user = decode_jwt(token)
                tokens.pop(user.metadata.get("connection_ref"), None)
            except InvalidTokenError:
                pass
        return {"success": True}


tokens: dict[str, tuple[Actor, int]] = {}


def actor_from_session() -> Actor:
    return actor_from_user(cl.user_session.get("user"))


def actor_from_user(user) -> Actor:
    if not user:
        raise ServiceError("sign_in_required")
    if fixture_mode() and user.metadata.get("demo") and user.identifier.removeprefix("dev-") in DEMO_ROLES:
        return Actor(user.identifier, user.identifier, demo_role=user.identifier[4:])
    actor, expires = tokens.get(user.metadata.get("connection_ref"), (None, 0))
    if not actor or actor.id != user.identifier or expires <= time.time():
        raise ServiceError("sign_in_required")
    return actor
