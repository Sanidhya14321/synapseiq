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
from backend.introspect import inspect, pii_columns, workspace_settings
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
        self._unlockable: dict[str, tuple[float, list[str]]] = {}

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

    def unlockable(self, workspace) -> list[str]:
        """Tables in the connected database that SynapseIQ doesn't share yet (schemas left out at connect time)."""
        source = self._source(workspace)
        if not source:
            return []
        hit = self._unlockable.get(workspace)
        if hit and time.monotonic() - hit[0] < 10:
            return hit[1]
        settings = source["data"]["settings"]
        url = self.cipher.decrypt(source["data"]["url"].encode()).decode()
        try:  # names only: cheap enough to check on every question
            with psycopg.connect(url, connect_timeout=5) as conn:
                found = [f"{s}.{n}" for s, n in conn.execute(
                    "SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema NOT IN "
                    "('pg_catalog', 'information_schema') AND table_schema NOT LIKE 'pg_%%'").fetchall()]
        except psycopg.Error:
            return []
        shared = set(settings.get("extra_tables", []))
        names = sorted(name for name in found if name.split(".", 1)[0] not in settings["allowed_schemas"]
                       and name not in shared)
        self._unlockable[workspace] = (time.monotonic(), names)
        return names

    def request_table(self, workspace, table, reason, actor, email, roles, correlation) -> dict:
        """Ask to share one more table. An owner asking for their own database adds it straight away."""
        require(table in self.unlockable(workspace), 404, "not_unlockable",
                "That table isn't in this database, or it's already shared.")
        reason = " ".join(str(reason or "").split())[:300] or "Asked from a question in SynapseIQ."
        request_id = "req_" + secrets.token_hex(6)
        with self.store.transaction(SPACE) as conn:
            self.store.put(conn, SPACE, "access_requests", request_id, actor, correlation, {
                "kind": "table", "workspace": workspace, "table": table, "column": None, "reason": reason,
                "status": "pending", "requested_by": actor, "email": email, "at": time.time()})
        if "reviewer" in roles:
            return self.decide_request(workspace, request_id, "approved", actor, correlation, own=True)
        return {"id": request_id, "status": "pending"}

    def access_requests(self, workspace, actor, owner: bool) -> list[dict]:
        rows = self.store.records(SPACE, "access_requests", latest=True, limit=200)
        return [{"id": r["id"], **{k: v for k, v in r["data"].items() if k != "requested_by"},
                 "mine": r["data"]["requested_by"] == actor} for r in rows
                if r["data"]["workspace"] == workspace and (owner or r["data"]["requested_by"] == actor)]

    def decide_request(self, workspace, request_id, decision, actor, correlation, own=False) -> dict:
        require(decision in ("approved", "declined"), 422, "invalid_decision", "Decision must be approved or declined.")
        with self.store.transaction(SPACE) as conn:
            found = self.store.record(conn, SPACE, "access_requests", request_id)
            require(found and found["data"]["workspace"] == workspace, 404, "not_found", "Request not found.")
            require(found["data"]["status"] == "pending", 409, "already_decided", "This request was already decided.")
            require(own or found["data"]["requested_by"] != actor, 403, "separation_of_duties",
                    "Someone other than the requester must decide.")
            data = {**found["data"], "status": decision, "decided_by": actor, "decided_at": time.time()}
            self.store.put(conn, SPACE, "access_requests", request_id, actor, correlation, data,
                           expected_version=found["version"])
            if decision == "approved":
                source = self.store.record(conn, SPACE, "sources", workspace)
                settings = dict(source["data"]["settings"])
                if data.get("kind") == "table":  # share the table; its personal-looking columns stay withheld
                    url = self.cipher.decrypt(source["data"]["url"].encode()).decode()
                    columns = inspect(url, [data["table"].split(".", 1)[0]])["tables"].get(data["table"], [])
                    settings["extra_tables"] = sorted({*settings.get("extra_tables", []), data["table"]})
                    settings["pii"] = {**settings.get("pii", {}), **pii_columns({data["table"]: columns})}
                else:
                    pii = {t: [c for c in cols if not (t == data["table"] and c == data["column"])]
                           for t, cols in settings.get("pii", {}).items()}
                    settings["pii"] = {t: cols for t, cols in pii.items() if cols}
                record = {**source["data"], "settings": settings}
                self.store.put(conn, SPACE, "sources", workspace, actor, correlation, record,
                               expected_version=source["version"])
        if decision == "approved":
            self._activate(workspace, record)  # new adapter: includes any newly shared table
            self._unlockable.pop(workspace, None)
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
        adapter = Warehouse(url, schemas=data["settings"]["allowed_schemas"],
                            tables=data["settings"].get("extra_tables", []))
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
                 "created_at": int(r["data"]["created_at"]), "synapse": self.servers.status(r["id"]),
                 "synapse_activity": self.servers.history(r["id"]), "saved_tools": self.saved_tools(r["id"]),
                 "dataset": bool(r["data"].get("dataset"))}
                for r in self.store.records(SPACE, "sources", latest=True, limit=1000)
                if r["data"].get("owner") == actor and not r["data"].get("removed") and r["id"] in self.settings]

    def url(self, workspace) -> str:
        """The decrypted connection URL of a connected workspace (server-side use only; never returned)."""
        found = self._source(workspace)
        require(found and not found["data"].get("removed"), 404, "not_connected", "That workspace isn't a connected database.")
        return self.cipher.decrypt(found["data"]["url"].encode()).decode()

    def columns(self, workspace) -> dict[str, list[tuple[str, str]]]:
        """Tables and (column, type) of a connected workspace, as its own role sees them; cached for 30 s."""
        cache = self.__dict__.setdefault("_columns", {})
        hit = cache.get(workspace)
        if hit and time.time() - hit[0] < 30:
            return hit[1]
        settings = self.settings.get(workspace, {})
        found = inspect(self.url(workspace), None)["tables"]
        allowed = set(settings.get("allowed_schemas", [])), set(settings.get("extra_tables", []))
        tables = {t: cols for t, cols in found.items() if t.split(".", 1)[0] in allowed[0] or t in allowed[1]}
        cache[workspace] = (time.time(), tables)
        return tables

    def forget_columns(self, workspace):
        self.__dict__.setdefault("_columns", {}).pop(workspace, None)

    def owned(self, actor) -> list[str]:
        """Connected workspaces (databases and datasets) the person owns or co-owns."""
        roles = self.memberships(actor)
        return [ws for ws, grant in roles.items() if ws in self.settings and self._source(ws)
                and "reviewer" in grant.get("roles", [])]

    def connect(self, actor, email, name, url, schemas, correlation) -> dict:
        require(url.startswith(("postgresql://", "postgres://")), 422, "invalid_url",
                "Paste a PostgreSQL connection URL: postgresql://user:password@host:5432/database")
        require(len([s for s in self.mine(actor) if not s.get("dataset")]) < MAX_SOURCES, 409, "source_limit",
                f"You can connect up to {MAX_SOURCES} databases.")
        return self.register(actor, email, name, url, schemas, correlation)

    def register(self, actor, email, name, url, schemas, correlation, dataset=False, workspace=None) -> dict:
        name = name.strip()
        require(NAME.fullmatch(name), 422, "invalid_name", "Use 2-40 letters, digits, spaces, dots or dashes.")
        try:
            found = inspect(url, schemas or None)
        except psycopg.Error as exc:
            reason = str(exc).splitlines()[0].split("FATAL:")[-1].strip()[:200]
            require(False, 422, "connection_failed", f"Couldn't connect: {reason}")
        require(found["tables"], 422, "no_tables", "Connected, but found no tables this role can read.")
        base = workspace or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:32] or "data"
        workspace, n = base, 2
        while workspace in self.settings or self.route_id(workspace) in self.aliases:
            workspace, n = f"{base}_{n}", n + 1
        settings = workspace_settings(found["tables"])
        data = {"owner": actor, "name": name, "url": self.cipher.encrypt(url.encode()).decode(), "display": masked(url),
                "settings": settings, "tables": len(found["tables"]), "writable": bool(found["writable"]),
                "created_at": time.time(), "dataset": dataset}
        with self.store.transaction(SPACE) as conn:
            self.store.put(conn, SPACE, "sources", workspace, actor, correlation, data)
            self._set_member(conn, workspace, actor, email, OWNER, actor, correlation)
        self._activate(workspace, data)
        self.catalog.refresh(workspace, actor=actor)
        self.build_server(workspace, actor)
        return {"workspace": workspace, "name": name, "database": data["display"], "tables": data["tables"],
                "pii": settings["pii"], "writable": data["writable"]}

    # Saved questions become tools ---------------------------------------------------------------------------
    def saved_tools(self, workspace) -> list[dict]:
        rows = self.store.records(SPACE, "saved_tools", latest=True, limit=500)
        return sorted(({"slug": r["id"].split(":", 1)[1], **r["data"]} for r in rows
                       if r["id"].startswith(workspace + ":") and not r["data"].get("removed")),
                      key=lambda item: item["slug"])

    def save_tool(self, workspace, name, question, tool, arguments, actor, correlation) -> dict:
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]
        require(re.fullmatch(r"[a-z][a-z0-9_]{2,39}", slug or ""), 422, "invalid_name",
                "Name it in a few words, starting with a letter (for example: revenue by status).")
        require(slug not in {"glossary", "run_readonly_sql"} and not slug.startswith(("query_", "describe_")), 409,
                "reserved_name", "That name is taken by a built-in tool.")
        require(len(self.saved_tools(workspace)) < 50, 409, "tool_limit", "A workspace can save up to 50 tools.")
        with self.store.transaction(SPACE) as conn:
            found = self.store.record(conn, SPACE, "saved_tools", f"{workspace}:{slug}")
            self.store.put(conn, SPACE, "saved_tools", f"{workspace}:{slug}", actor, correlation, {
                "name": name.strip()[:80], "question": question.strip()[:300], "tool": tool, "arguments": arguments,
                "created_by": actor, "at": time.time()}, expected_version=found["version"] if found else None)
        self.build_server(workspace, actor, rebuild=True)
        return {"slug": slug, "server": self.servers.status(workspace)}

    def remove_tool(self, workspace, slug, actor, correlation):
        with self.store.transaction(SPACE) as conn:
            found = self.store.record(conn, SPACE, "saved_tools", f"{workspace}:{slug}")
            require(found and not found["data"].get("removed"), 404, "not_found", "Saved tool not found.")
            self.store.put(conn, SPACE, "saved_tools", f"{workspace}:{slug}", actor, correlation,
                           {**found["data"], "removed": True}, expected_version=found["version"])
        self.build_server(workspace, actor, rebuild=True)

    def saved_tool(self, workspace, slug) -> dict:
        found = next((t for t in self.saved_tools(workspace) if t["slug"] == slug), None)
        require(found, 404, "not_found", "Saved tool not found.")
        return found

    def build_server(self, workspace, actor, rebuild=False):
        """Have Synapse build (or rebuild with --discover) this workspace's own MCP server, one tool per table."""
        adapter = self.router.for_workspace(workspace)
        if rebuild and hasattr(adapter, "forget"):
            adapter.forget(workspace)
        datasets = adapter.discover(workspace)["datasets"]
        config = self.settings[workspace]
        self.servers.start(workspace, self.route_id(workspace), config.get("label") or workspace, datasets,
                           config.get("pii", {}), actor, rebuild=rebuild, saved=self.saved_tools(workspace))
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
