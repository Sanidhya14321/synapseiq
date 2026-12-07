"""Self-serve accounts: email + password sign-up into the workspaces a deployment opens for sign-up.

Enabled by SYNAPSEIQ_SIGNUP_WORKSPACES, e.g. {"shop": {"roles": ["reader", "sql", "analyst"]}} (optionally
"row_scopes"; "owner": false keeps a shared sample workspace from electing an owner). SYNAPSEIQ_SIGNUP_DOMAINS (comma-separated) limits who may sign up, e.g. "acme.com". The first
account in a workspace becomes its owner (adds reviewer, approver, operator, auditor); later accounts get the
configured roles. Passwords are scrypt-hashed; sessions are opaque `siq_ses_` bearers stored as SHA-256 digests
and expire after SESSION_SECONDS. Account grants live in the application store, next to static configured grants.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time

from backend.auth import PolicyError, require, token_digest

SPACE = "_accounts"
SESSION_PREFIX = "siq_ses_"
SESSION_SECONDS = 12 * 3600
OWNER_ROLES = ["reviewer", "approver", "operator", "auditor"]
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")


def actor_for(email: str) -> str:
    return "user-" + hashlib.sha256(email.lower().encode()).hexdigest()[:20]


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${derived.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, expected = stored.split("$")
        return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)).split("$")[2], expected)
    except ValueError:
        return False


class Accounts:
    def __init__(self, store):
        self.store = store
        self.workspaces = json.loads(os.environ.get("SYNAPSEIQ_SIGNUP_WORKSPACES", "{}"))
        self.domains = {d.strip().lower() for d in os.environ.get("SYNAPSEIQ_SIGNUP_DOMAINS", "").split(",") if d.strip()}

    @property
    def enabled(self) -> bool:
        return bool(self.workspaces) or os.environ.get("SYNAPSEIQ_ACCOUNTS") == "1"

    def _get(self, kind, key):
        with self.store.engine.connect() as conn:
            found = self.store.record(conn, SPACE, kind, key)
        return found

    def grants(self, actor: str) -> dict | None:
        """Configured-grant shape for a self-serve account, or None."""
        found = self._get("accounts", actor)
        return {"user": True, "workspaces": found["data"]["workspaces"]} if found else None

    def email_for(self, actor: str) -> str | None:
        found = self._get("accounts", actor)
        return found["data"]["email"] if found else None

    def signup(self, email: str, password: str, name: str, correlation: str) -> dict:
        require(self.enabled, 404, "signup_disabled", "Sign-up is not enabled on this deployment.")
        email = email.strip().lower()
        require(EMAIL.fullmatch(email), 422, "invalid_email", "Enter a valid email address.")
        require(not self.domains or email.rsplit("@", 1)[1] in self.domains, 403, "domain_not_allowed",
                "Sign-up is limited to approved email domains.")
        require(10 <= len(password) <= 200 and not password.isdigit() and password.lower() != email,
                422, "weak_password", "Use at least 10 characters, not only digits.")
        self.store.rate_limit(SPACE, "signup", "signup", maximum=20, per_tool=20, traffic_class="signup")
        actor = actor_for(email)
        require(self._get("accounts", actor) is None, 409, "account_exists", "An account with this email already exists.")
        with self.store.transaction(SPACE) as conn:  # owner election and account creation are one transaction
            require(self.store.record(conn, SPACE, "accounts", actor) is None, 409, "account_exists",
                    "An account with this email already exists.")
            workspaces = {}
            for workspace, grant in self.workspaces.items():
                roles = list(grant.get("roles", ["reader", "sql", "analyst"]))
                if grant.get("owner", True) and self.store.record(conn, SPACE, "owners", workspace) is None:
                    roles += [role for role in OWNER_ROLES if role not in roles]
                    self.store.put(conn, SPACE, "owners", workspace, actor, correlation, {"actor": actor})
                workspaces[workspace] = {"roles": roles, **({"row_scopes": grant["row_scopes"]} if grant.get("row_scopes") else {})}
            self.store.put(conn, SPACE, "accounts", actor, actor, correlation, {
                "email": email, "name": name.strip()[:80] or email.split("@")[0], "password": hash_password(password),
                "workspaces": workspaces, "created_at": time.time()})
        return {"actor": actor, "email": email, "workspaces": {w: g["roles"] for w, g in workspaces.items()}}

    def login(self, email: str, password: str, correlation: str) -> dict:
        email = email.strip().lower()
        actor = actor_for(email)
        self.store.rate_limit(SPACE, actor, "login", maximum=10, per_tool=10, traffic_class="login")
        found = self._get("accounts", actor)
        valid = check_password(password, found["data"]["password"] if found else hash_password("x" * 12))
        if not (found and valid):
            raise PolicyError(401, "invalid_credentials", "Email or password is incorrect.")
        token = SESSION_PREFIX + secrets.token_urlsafe(32)
        expires = time.time() + SESSION_SECONDS
        with self.store.transaction() as conn:
            self.store.put(conn, SPACE, "sessions", token_digest(token), actor, correlation,
                           {"actor": actor, "expires_at": expires, "revoked": False})
        return {"token": token, "actor": actor, "name": found["data"]["name"], "expires_at": int(expires)}

    def session(self, token: str) -> dict | None:
        found = self._get("sessions", token_digest(token))
        return found["data"] if found else None

    def logout(self, token: str, correlation: str) -> None:
        found = self._get("sessions", token_digest(token))
        if found and not found["data"].get("revoked"):
            with self.store.transaction() as conn:
                self.store.put(conn, SPACE, "sessions", token_digest(token), found["data"]["actor"], correlation,
                               {**found["data"], "revoked": True}, expected_version=found["version"])
