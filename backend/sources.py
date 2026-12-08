"""Connect your data from the web, and share it: data sources and workspace members.

A signed-in person connects a PostgreSQL database by URL. The backend discovers it (backend/introspect.py), creates a
workspace for it while running, and makes that person its owner. The URL is encrypted at rest (Fernet; key from
SYNAPSEIQ_DATA_KEY or a 0600 key file next to the application store) and never returned. Owners invite colleagues by
email as analysts or owners: memberships are keyed by the same email-derived actor id as self-serve accounts, so an
invite works before or after the colleague signs up.

`Router` is the warehouse adapter the server uses: each connected workspace gets its own `Warehouse`; every other
workspace keeps the configured adapter (fixture data or SYNAPSEIQ_WAREHOUSE_URL).
"""
from __future__ import annotations

import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from cryptography.fernet import Fernet, InvalidToken

from backend.accounts import EMAIL, OWNER_ROLES, actor_for
from backend.auth import require
from backend.introspect import inspect, workspace_settings
from backend.workspace_servers import WorkspaceServers, servers_root

SPACE = "_sources"
ANALYST = ["reader", "sql", "analyst"]
OWNER = ANALYST + OWNER_ROLES
MAX_SOURCES = int(os.environ.get("SYNAPSEIQ_MAX_SOURCES_PER_USER", "5"))
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{1,39}$")


class Router:
    """Adapter that serves each connected workspace from its own database and the rest from the default adapter."""

    def __init__(self, default):
        self.default, self.connected = default, {}

    def __getattr__(self, name):  # mode, store, and anything else the default adapter carries
        return getattr(self.default, name)

    def __setattr__(self, name, value):
        if name in {"default", "connected"}:
            object.__setattr__(self, name, value)
            return
        setattr(self.default, name, value)
        for adapter in self.connected.values():
            setattr(adapter, name, value)

    def for_workspace(self, workspace):
        return self.connected.get(workspace, self.default)

    def discover(self, workspace, conn=None):
        return self.for_workspace(workspace).discover(workspace, conn=conn)

    def apply_fixture_event(self, workspace, *args):
        return self.for_workspace(workspace).apply_fixture_event(workspace, *args)

    def query(self, workspace, *args):
        return self.for_workspace(workspace).query(workspace, *args)

    def explain(self, workspace, *args):
        return self.for_workspace(workspace).explain(workspace, *args)

    def score(self, workspace, *args):
        return self.for_workspace(workspace).score(workspace, *args)

    def submit(self, workspace, *args):
        return self.for_workspace(workspace).submit(workspace, *args)

    def job(self, workspace, *args):
        return self.for_workspace(workspace).job(workspace, *args)


def _cipher(database_url: str) -> Fernet:
    key = os.environ.get("SYNAPSEIQ_DATA_KEY")
    if not key:
        path = Path(os.environ.get("SYNAPSEIQ_DATA_KEY_FILE") or (
            Path(database_url.removeprefix("sqlite:///")).with_name("data.key") if database_url.startswith("sqlite:///")
            else Path(".synapseiq/data.key")))
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(Fernet.generate_key())
            os.chmod(path, 0o600)
        key = path.read_bytes().strip()
    return Fernet(key)


def masked(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.username or ''}@{parts.hostname or ''}{f':{parts.port}' if parts.port else ''}{parts.path}"


class Sources:
    def __init__(self, store, settings, aliases, router, catalog, database_url, route_id, auth=None):
        self.store, self.settings, self.aliases, self.router, self.catalog = store, settings, aliases, router, catalog
        self.auth = auth
        self.cipher, self.route_id = _cipher(database_url), route_id
        self.servers = WorkspaceServers(store, servers_root(database_url))

    # Memberships -------------------------------------------------------------------------------------------
    def memberships(self, actor: str) -> dict:
        with self.store.engine.connect() as conn:
            found = self.store.record(conn, SPACE, "memberships", actor)
        return {w: g for w, g in (found["data"] if found else {}).items() if w in self.settings}

    def _set_member(self, conn, workspace, actor, email, roles, by, correlation):
        found = self.store.record(conn, SPACE, "memberships", actor)
        mine = dict(found["data"]) if found else {}
        if roles:
            mine[workspace] = {"roles": roles}
        else:
            mine.pop(workspace, None)
        self.store.put(conn, SPACE, "memberships", actor, by, correlation, mine,
                       expected_version=found["version"] if found else None)
        listed = self.store.record(conn, SPACE, "members", workspace)
        members = dict(listed["data"]) if listed else {}
        if roles:
            members[actor] = {"email": email, "roles": roles, "added_at": time.time(), "added_by": by}
        else:
            members.pop(actor, None)
        self.store.put(conn, SPACE, "members", workspace, by, correlation, members,
                       expected_version=listed["version"] if listed else None)

    def members(self, workspace) -> list[dict]:
        with self.store.engine.connect() as conn:
            found = self.store.record(conn, SPACE, "members", workspace)
        return [{"id": actor, "email": m["email"], "role": "owner" if "reviewer" in m["roles"] else "analyst",
                 "added_at": int(m["added_at"])} for actor, m in sorted((found["data"] if found else {}).items(),
                                                                         key=lambda item: item[1]["added_at"])]

    def invite(self, workspace, email, role, by, correlation) -> dict:
        email = email.strip().lower()
        require(EMAIL.fullmatch(email), 422, "invalid_email", "Enter a valid email address.")
        require(role in {"analyst", "owner"}, 422, "invalid_role", "Role must be analyst or owner.")
        actor = actor_for(email)
        with self.store.transaction(SPACE) as conn:
            self._set_member(conn, workspace, actor, email, OWNER if role == "owner" else ANALYST, by, correlation)
        return {"id": actor, "email": email, "role": role}

    def remove_member(self, workspace, actor, by, correlation):
        require(actor != by, 409, "owner_required", "You can't remove yourself from a workspace you own.")
        with self.store.transaction(SPACE) as conn:
            listed = self.store.record(conn, SPACE, "members", workspace)
            require(listed and actor in listed["data"], 404, "not_found", "Member not found.")
            self._set_member(conn, workspace, actor, listed["data"][actor]["email"], None, by, correlation)

    # Access requests ---------------------------------------------------------------------------------------
    def request_column(self, workspace, table, column, reason, actor, email, correlation) -> dict:
        """Ask the owner to release a column withheld as personal data (name-based detection over-matches)."""
        withheld = self.settings[workspace].get("pii", {}).get(table, [])
        require(column in withheld, 404, "not_withheld", "That column is not withheld in this workspace.")
        require(self._source(workspace), 409, "not_connected", "Only connected databases have editable column rules.")
        from mcp_server.catalog import SENSITIVE_NAME
        require(not SENSITIVE_NAME.search(column), 409, "always_withheld",
                "Emails, phone numbers, addresses, passwords and similar columns are always withheld.")
        reason = " ".join(str(reason or "").split())[:300]
        require(len(reason) >= 5, 422, "reason_required", "Say why you need this column.")
        request_id = "req_" + secrets.token_hex(6)
        with self.store.transaction(SPACE) as conn:
            self.store.put(conn, SPACE, "access_requests", request_id, actor, correlation, {
                "workspace": workspace, "table": table, "column": column, "reason": reason, "status": "pending",
                "requested_by": actor, "email": email, "at": time.time()})
        return {"id": request_id, "status": "pending"}

    def access_requests(self, workspace, actor, owner: bool) -> list[dict]:
        rows = self.store.records(SPACE, "access_requests", latest=True, limit=200)
        return [{"id": r["id"], **{k: v for k, v in r["data"].items() if k != "requested_by"},
                 "mine": r["data"]["requested_by"] == actor} for r in rows
                if r["data"]["workspace"] == workspace and (owner or r["data"]["requested_by"] == actor)]

    def decide_request(self, workspace, request_id, decision, actor, correlation) -> dict:
        require(decision in ("approved", "declined"), 422, "invalid_decision", "Decision must be approved or declined.")
        with self.store.transaction(SPACE) as conn:
            found = self.store.record(conn, SPACE, "access_requests", request_id)
            require(found and found["data"]["workspace"] == workspace, 404, "not_found", "Request not found.")
            require(found["data"]["status"] == "pending", 409, "already_decided", "This request was already decided.")
            require(found["data"]["requested_by"] != actor, 403, "separation_of_duties",
                    "Someone other than the requester must decide.")
            data = {**found["data"], "status": decision, "decided_by": actor, "decided_at": time.time()}
            self.store.put(conn, SPACE, "access_requests", request_id, actor, correlation, data,
                           expected_version=found["version"])
            if decision == "approved":
                source = self.store.record(conn, SPACE, "sources", workspace)
                settings = source["data"]["settings"]
                pii = {t: [c for c in cols if not (t == data["table"] and c == data["column"])]
                       for t, cols in settings.get("pii", {}).items()}
                pii = {t: cols for t, cols in pii.items() if cols}
                record = {**source["data"], "settings": {**settings, "pii": pii}}
                self.store.put(conn, SPACE, "sources", workspace, actor, correlation, record,
                               expected_version=source["version"])
        if decision == "approved":
            self.settings[workspace]["pii"] = pii
            self.catalog.refresh(workspace, actor=actor)
            self.build_server(workspace, actor, rebuild=True)  # Synapse --discover: the tool now shows the column
        return {"id": request_id, "status": decision}

    def _source(self, workspace):
        with self.store.engine.connect() as conn:
            return self.store.record(conn, SPACE, "sources", workspace)

    # Data sources ------------------------------------------------------------------------------------------
    def _activate(self, workspace, data):
        from backend.warehouse import Warehouse
        url = self.cipher.decrypt(data["url"].encode()).decode()
        adapter = Warehouse(url, schemas=data["settings"]["allowed_schemas"])
        adapter.store = self.store
        self.router.connected[workspace] = adapter
        self.settings[workspace] = {**data["settings"], "label": data["name"]}
        self.aliases[self.route_id(workspace)] = workspace
        self._services(workspace, add=True)

    def _services(self, workspace, add):
        """Service identities (Curator, evaluator, notifier) keep their configured roles on connected workspaces,
        as `make connect` grants them, so verified queries, evaluations and reports work there too."""
        for config in (self.auth.grants.values() if self.auth else ()):
            spaces = config.setdefault("workspaces", {})
            if config.get("user") and not any("evaluator" in g.get("roles", []) for g in spaces.values()):
                continue
            if not add:
                spaces.pop(workspace, None)
                continue
            roles = sorted({role for name, grant in spaces.items() if name != workspace for role in grant.get("roles", [])})
            if roles:
                spaces[workspace] = {"roles": roles}

    def load(self):
        """Re-register every connected database after a restart."""
        for record in self.store.records(SPACE, "sources", latest=True, limit=1000):
            if not record["data"].get("removed"):
                try:
                    self._activate(record["id"], record["data"])
                except (InvalidToken, KeyError, ValueError):
                    continue

    def mine(self, actor) -> list[dict]:
        return [{"workspace": r["id"], "name": r["data"]["name"], "database": r["data"]["display"],
                 "tables": r["data"]["tables"], "pii": r["data"]["settings"]["pii"], "writable": r["data"]["writable"],
                 "created_at": int(r["data"]["created_at"]), "synapse": self.servers.status(r["id"])}
                for r in self.store.records(SPACE, "sources", latest=True, limit=1000)
                if r["data"].get("owner") == actor and not r["data"].get("removed") and r["id"] in self.settings]

    def connect(self, actor, email, name, url, schemas, correlation) -> dict:
        name = name.strip()
        require(NAME.fullmatch(name), 422, "invalid_name", "Use 2-40 letters, digits, spaces, dots or dashes.")
        require(url.startswith(("postgresql://", "postgres://")), 422, "invalid_url",
                "Paste a PostgreSQL connection URL: postgresql://user:password@host:5432/database")
        require(len(self.mine(actor)) < MAX_SOURCES, 409, "source_limit", f"You can connect up to {MAX_SOURCES} databases.")
        try:
            found = inspect(url, schemas or None)
        except psycopg.Error as exc:
            reason = str(exc).splitlines()[0].split("FATAL:")[-1].strip()[:200]
            require(False, 422, "connection_failed", f"Couldn't connect: {reason}")
        require(found["tables"], 422, "no_tables", "Connected, but found no tables this role can read.")
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:32] or "data"
        workspace, n = base, 2
        while workspace in self.settings or self.route_id(workspace) in self.aliases:
            workspace, n = f"{base}_{n}", n + 1
        settings = workspace_settings(found["tables"])
        data = {"owner": actor, "name": name, "url": self.cipher.encrypt(url.encode()).decode(), "display": masked(url),
                "settings": settings, "tables": len(found["tables"]), "writable": bool(found["writable"]),
                "created_at": time.time()}
        with self.store.transaction(SPACE) as conn:
            self.store.put(conn, SPACE, "sources", workspace, actor, correlation, data)
            self._set_member(conn, workspace, actor, email, OWNER, actor, correlation)
        self._activate(workspace, data)
        self.catalog.refresh(workspace, actor=actor)
        self.build_server(workspace, actor)
        return {"workspace": workspace, "name": name, "database": data["display"], "tables": data["tables"],
                "pii": settings["pii"], "writable": data["writable"]}

    def build_server(self, workspace, actor, rebuild=False):
        """Have Synapse build (or rebuild with --discover) this workspace's own MCP server, one tool per table."""
        adapter = self.router.for_workspace(workspace)
        if rebuild and hasattr(adapter, "forget"):
            adapter.forget(workspace)
        datasets = adapter.discover(workspace)["datasets"]
        config = self.settings[workspace]
        self.servers.start(workspace, self.route_id(workspace), config.get("label") or workspace, datasets,
                           config.get("pii", {}), actor, rebuild=rebuild)
        return self.servers.status(workspace)

    def disconnect(self, workspace, actor, correlation):
        with self.store.transaction(SPACE) as conn:
            found = self.store.record(conn, SPACE, "sources", workspace)
            require(found and found["data"].get("owner") == actor and not found["data"].get("removed"), 404,
                    "not_found", "Data source not found.")
            self.store.put(conn, SPACE, "sources", workspace, actor, correlation,
                           {**found["data"], "removed": True, "url": ""}, expected_version=found["version"])
        self.router.connected.pop(workspace, None)
        self._services(workspace, add=False)
        self.settings.pop(workspace, None)
        self.aliases.pop(self.route_id(workspace), None)
