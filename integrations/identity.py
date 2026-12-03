import asyncio
import os
from uuid import UUID

import jwt

from agent.contracts import Actor, ServiceError


class EntraIdentity:
    def __init__(self, tenant: str, audience: str, scope: str = "access_as_user"):
        self.tenant = str(UUID(tenant))
        self.audience = audience
        self.scope = scope
        base = f"https://login.microsoftonline.com/{self.tenant}"
        self.jwks = jwt.PyJWKClient(f"{base}/discovery/v2.0/keys", timeout=5)
        self.issuer = f"{base}/v2.0"

    @classmethod
    def configured(cls):
        return cls(os.environ["SYNAPSEIQ_ENTRA_TENANT"], os.environ["SYNAPSEIQ_ENTRA_AUDIENCE"],
                   os.getenv("SYNAPSEIQ_ENTRA_USER_SCOPE", "access_as_user"))

    def _claims(self, token):
        key = self.jwks.get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256"], audience=self.audience, issuer=self.issuer,
                          options={"require": ["exp", "nbf", "iat", "oid", "tid", "scp"]})

    async def authenticate(self, token) -> tuple[Actor, int]:
        if not isinstance(token, str) or not 1 <= len(token) <= 16384:
            raise ServiceError("sign_in_required")
        try:
            claims = await asyncio.to_thread(self._claims, token)
            if claims["tid"] != self.tenant or self.scope not in claims["scp"].split():
                raise ValueError("API scope missing")
            return Actor(str(UUID(claims["oid"])), token, self.tenant), claims["exp"]
        except (jwt.PyJWTError, ValueError, AttributeError, TypeError) as exc:
            raise ServiceError("sign_in_required") from exc


class EntraDeliveryIdentity(EntraIdentity):
    def __init__(self, tenant, audience, object_id):
        super().__init__(tenant, audience)
        self.object_id = str(UUID(object_id))

    def _claims(self, token):
        key = self.jwks.get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256"], audience=self.audience, issuer=self.issuer,
                          options={"require": ["exp", "nbf", "iat", "oid", "tid", "roles"]})

    async def authenticate(self, token):
        if not isinstance(token, str) or not 1 <= len(token) <= 16384:
            raise ServiceError("sign_in_required")
        try:
            claims = await asyncio.to_thread(self._claims, token)
            if (claims["tid"] != self.tenant or claims["oid"] != self.object_id or claims.get("scp")
                    or not isinstance(claims["roles"], list) or "ChannelDelivery" not in claims["roles"]):
                raise ValueError("Channel delivery permission missing")
            return claims["oid"]
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise ServiceError("sign_in_required") from exc
