"""Bearer verification and workspace-scoped principals."""
from dataclasses import dataclass, field
import base64
import binascii
import hashlib
import hmac
import time
import json
import os
import re
from typing import Any

import jwt


class PolicyError(Exception):
    def __init__(self, status: int, code: str, message: str, **details: Any):
        self.status, self.code, self.message, self.details = status, code, message, details
        super().__init__(message)

    def payload(self, correlation_id: str) -> dict:
        return {
            "error": {"code": self.code, "message": self.message, "details": self.details},
            "correlation_id": correlation_id,
        }


def require(condition: Any, status: int, code: str, message: str) -> None:
    if not condition:
        raise PolicyError(status, code, message)


def identifier(value: str) -> str:
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", value),
            422, "invalid_id", "Use a valid stable identifier.")
    return value


@dataclass(frozen=True)
class Grant:
    roles: frozenset[str]
    datasets: frozenset[str] | None = None
    models: frozenset[str] | None = None
    row_scopes: dict[str, str] = field(default_factory=dict)
    actor: str = ""


@dataclass(frozen=True)
class Principal:
    actor: str
    grants: dict[str, Grant]
    user: bool = False
    assertion: str = field(default="", repr=False, compare=False)
    expires_at: int | None = None
    via_token: bool = False

    def access(self, workspace: str, *roles: str) -> Grant:
        grant = self.grants.get(workspace)
        require(grant and (not roles or grant.roles.intersection(roles)),
                403, "forbidden", "Workspace or operation is outside this identity's access.")
        return grant


def route_id(workspace: str) -> str:
    if re.fullmatch(r"[a-zA-Z0-9_-]+", workspace):
        return workspace
    return "~" + base64.urlsafe_b64encode(workspace.encode()).decode().rstrip("=")


def resolve_workspace(workspace: str) -> str:
    if not workspace.startswith("~"):
        return workspace
    encoded = workspace[1:]
    try:
        result = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True).decode()
    except (ValueError, UnicodeError, binascii.Error) as exc:
        raise PolicyError(404, "not_found", "Workspace not found.") from exc
    require(route_id(result) == workspace, 404, "not_found", "Workspace not found.")
    return result


FIXTURE_GRANTS = {
    "dev-analyst": {"user": True, "workspaces": {"retail": {"roles": ["analyst"]}}},
    "dev-south": {"user": True, "workspaces": {"retail": {"roles": ["analyst"], "row_scopes": {"region": "South"}}}},
    "dev-operator": {"user": True, "workspaces": {"retail": {"roles": ["analyst", "operator"]}}},
    "dev-reviewer": {"user": True, "workspaces": {"retail": {"roles": ["analyst", "reviewer", "operator"]}}},
    "dev-steward": {"user": True, "workspaces": {"retail": {"roles": ["analyst", "reviewer"]}}},
    "dev-curator": {"workspaces": {"retail": {"roles": ["curator", "analyst", "operator"]}}},
    "dev-notifier": {"workspaces": {"retail": {"roles": ["notifier"]}}},
    "dev-federated": {"user": True, "workspaces": {"retail": {"roles": ["analyst"]}, "warehouse": {"roles": ["analyst"]}}},
    "dev-warehouse": {"user": True, "workspaces": {"warehouse": {"roles": ["analyst"]}}},
}


TOKEN_PREFIX = "siq_pat_"
# Personal access tokens are for AI tools and scripts: read-only, whatever the owner's other roles.
TOKEN_ROLES = frozenset({"analyst", "reader", "sql"})


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    def __init__(self, mode: str):
        self.mode = mode
        self.token_lookup = None  # set by the app: digest -> stored token record data, or None
        self.session_lookup = None  # set by the app when self-serve accounts are enabled: token -> session data
        self.account_grants = None  # actor -> configured-grant shape for a self-serve account
        self.membership_lookup = None  # actor -> {workspace: grant} from connected data sources and invites
        self.grants = json.loads(os.environ["SYNAPSEIQ_GRANTS_JSON"]) if "SYNAPSEIQ_GRANTS_JSON" in os.environ else (FIXTURE_GRANTS if mode == "fixture" else {})
        self.tokens = json.loads(os.environ.get("SYNAPSEIQ_FIXTURE_TOKENS_JSON", json.dumps({key: key for key in FIXTURE_GRANTS}))) if mode == "fixture" else {}
        self.hmac_secrets = json.loads(os.environ.get("SYNAPSEIQ_EVENT_HMAC_JSON", "{}"))
        self.tenant = os.environ.get("SYNAPSEIQ_ENTRA_TENANT", "")
        self.audience = os.environ.get("SYNAPSEIQ_ENTRA_AUDIENCE", "")
        self.delegated_scope = os.environ.get("SYNAPSEIQ_ENTRA_USER_SCOPE", "access_as_user")
        if mode == "azure":
            require(re.fullmatch(r"[a-fA-F0-9-]{36}", self.tenant) and self.audience,
                    500, "configuration_error", "Azure mode requires an Entra tenant and audience.")
            self.issuer = f"https://login.microsoftonline.com/{self.tenant}/v2.0"
            self.jwks = jwt.PyJWKClient(
                f"https://login.microsoftonline.com/{self.tenant}/discovery/v2.0/keys", timeout=5
            )

    def authenticate(self, header: str | None) -> Principal:
        scheme, _, token = (header or "").partition(" ")
        require(scheme.lower() == "bearer" and 1 <= len(token) <= 16384,
                401, "unauthorized", "A bearer token is required.")
        app_roles = None
        expires_at = None
        if token.startswith(TOKEN_PREFIX):
            return self._personal(token)
        if token.startswith("siq_ses_"):
            session = self.session_lookup(token) if self.session_lookup else None
            require(session and not session.get("revoked") and session["expires_at"] > time.time(),
                    401, "unauthorized", "Your session has ended. Sign in again.")
            config = self.config_for(session["actor"])
            require(config and config.get("user"), 403, "forbidden", "Identity has no configured access.")
            return self._principal(session["actor"], config, True, None, "", int(session["expires_at"]))
        if self.mode == "fixture":
            actor = next((name for secret, name in self.tokens.items() if hmac.compare_digest(secret, token)), None)
            require(actor, 401, "unauthorized", "Invalid bearer credentials.")
            user = self.grants.get(actor, {}).get("user", False)
        else:
            try:
                key = self.jwks.get_signing_key_from_jwt(token).key
                claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.audience,
                                    issuer=self.issuer, options={"require": ["exp", "nbf", "iat", "oid", "tid"]})
            except jwt.PyJWTError as exc:
                raise PolicyError(401, "unauthorized", "Invalid bearer credentials.") from exc
            actor = claims["oid"]
            expires_at = claims["exp"]
            scoped = claims.get("scp", "")
            user = self.delegated_scope in scoped.split()
            if not user:
                app_roles = set(claims.get("roles", ()))
            require(claims["tid"] == self.tenant and (user or (not scoped and claims.get("roles"))),
                    401, "unauthorized", "The API permission is missing.")
        config = self.config_for(actor)
        require(config and bool(config.get("user", False)) == bool(user),
                403, "forbidden", "Identity has no configured access.")
        return self._principal(actor, config, user, app_roles, token, expires_at)

    def config_for(self, actor: str) -> dict | None:
        """Static configured grants, else self-serve account grants; plus workspace memberships (connected data, invites)."""
        base = self.grants.get(actor) or (self.account_grants(actor) if self.account_grants else None)
        extra = self.membership_lookup(actor) if self.membership_lookup else None
        if not extra or (base and not base.get("user")):
            return base
        return {**(base or {}), "user": True, "workspaces": {**(base or {}).get("workspaces", {}), **extra}}

    def _personal(self, token: str) -> Principal:
        """A personal access token: the owner's current grants, cut down to read roles, until expiry or revocation."""
        record = self.token_lookup(token_digest(token)) if self.token_lookup else None
        require(record and not record.get("revoked") and record["expires_at"] > time.time(),
                401, "unauthorized", "Invalid, expired or revoked access token.")
        config = self.config_for(record["actor"])
        require(config and config.get("user"), 403, "forbidden", "The token owner no longer has configured access.")
        principal = self._principal(record["actor"], config, True, None, "", int(record["expires_at"]))
        grants = {workspace: Grant(grant.roles & TOKEN_ROLES, grant.datasets, grant.models, grant.row_scopes, grant.actor)
                  for workspace, grant in principal.grants.items() if grant.roles & TOKEN_ROLES}
        return Principal(principal.actor, grants, True, "", principal.expires_at, via_token=True)

    def principal_for(self, actor: str) -> Principal:
        """The configured grants of a stored owner, without a credential (scheduled report runs).

        Roles, dataset allowlists and row scopes are the owner's current configuration, so revoking
        access stops their scheduled reports. No delegated assertion exists, so Azure user reads
        fail closed with delegation_unavailable rather than falling back to a service identity.
        """
        config = self.config_for(actor)
        require(config, 403, "forbidden", "The report owner no longer has configured access.")
        return self._principal(actor, config, bool(config.get("user", False)), None, "", None)

    def _principal(self, actor, config, user, app_roles, token, expires_at) -> Principal:
        return Principal(
            identifier(actor),
            {workspace: Grant(
                frozenset(value["roles"]) if app_roles is None else frozenset(app_roles.intersection(value["roles"])),
                frozenset(value["datasets"]) if "datasets" in value else None,
                frozenset(value["models"]) if "models" in value else None,
                value.get("row_scopes", {}), actor,
            ) for workspace, value in config["workspaces"].items()},
            user, token if self.mode == "azure" and user else "", expires_at,
        )

    def event_actor(self, workspace: str, stamp: str, signature: str, body: bytes, now: float) -> Principal:
        secret = self.hmac_secrets.get(workspace)
        require(secret and re.fullmatch(r"[0-9]{1,12}", stamp) and abs(now - int(stamp)) <= 300
                and re.fullmatch(r"[0-9a-f]{64}", signature),
                401, "unauthorized", "Invalid catalog notification credentials.")
        mac = hmac.digest(secret.encode(), stamp.encode() + b"." + body, "sha256").hex()
        require(hmac.compare_digest(mac, signature), 401, "unauthorized", "Invalid catalog notification credentials.")
        return Principal("catalog-notifier", {workspace: Grant(frozenset({"notifier"}))})
