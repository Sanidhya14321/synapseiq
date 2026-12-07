"""Connect your own PostgreSQL database: one command from a URL to a governed SynapseIQ workspace.

  make connect URL=postgresql://reader@localhost:5432/shop            # inspect, write config, start the stack
  python -m automation.connect postgresql://reader@host/db --schemas public,sales --no-start

It discovers tables, flags likely personal-data columns as PII (withheld from every answer and tool), warns
when the role can write, and writes a workspace manifest, catalog metadata, local sign-in grants and an env
file under .synapseiq/connect/<workspace>/. Review `workspaces.json` before sharing access: add
`row_scope_columns` (for example {"public.orders": "region"}) to restrict users to their rows.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = ("pg_catalog", "information_schema", "pg_toast")
PII = re.compile(r"(^|_)(e?mail|email_address|phone|mobile|tel|ssn|social_security|passport|national_id|tax_id|"
                 r"address|street|address_line\d?|postcode|post_code|zip|zipcode|birth|dob|date_of_birth|"
                 r"first_name|last_name|full_name|surname|ip|ip_address|iban|account_number|card|card_number|"
                 r"password|secret|token|license_number)($|_)", re.I)
# Fixture sign-ins (password local-demo) and their roles on the connected workspace.
LOCAL_USERS = {
    "dev-analyst": ["reader", "sql", "analyst"], "dev-operator": ["reader", "sql", "analyst", "operator"],
    "dev-reviewer": ["reader", "sql", "analyst", "reviewer", "approver", "operator", "auditor"],
    "dev-steward": ["reader", "sql", "analyst", "reviewer"], "dev-evaluator": ["reader", "sql", "evaluator"],
}
SERVICES = {"dev-curator": ["curator", "reader", "analyst", "operator", "auditor"], "dev-notifier": ["notifier"]}


def workspace_id(url: str, given: str | None) -> str:
    name = given or (urlsplit(url).path.strip("/") or "warehouse")
    name = re.sub(r"[^a-z0-9_-]+", "_", name.lower()).strip("_")[:40]
    return name or "warehouse"


def inspect(url: str, schemas: list[str] | None) -> dict:
    with psycopg.connect(url, connect_timeout=8) as conn:
        rows = conn.execute(
            "SELECT c.table_schema, c.table_name, c.column_name, c.data_type FROM information_schema.columns c "
            "JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
            "WHERE c.table_schema <> ALL(%s) AND c.table_schema NOT LIKE 'pg_temp%%' "
            "ORDER BY c.table_schema, c.table_name, c.ordinal_position", (list(SYSTEM),)).fetchall()
        tables: dict[str, list[tuple[str, str]]] = {}
        for schema, table, column, kind in rows:
            if schemas and schema not in schemas:
                continue
            tables.setdefault(f"{schema}.{table}", []).append((column, kind))
        writable = [name for name in tables if conn.execute(
            "SELECT has_table_privilege(%s, 'INSERT') OR has_table_privilege(%s, 'UPDATE') "
            "OR has_table_privilege(%s, 'DELETE')", (name, name, name)).fetchone()[0]]
        user = conn.execute("SELECT current_user").fetchone()[0]
    return {"tables": tables, "writable": writable, "user": user}


def configure(url: str, found: dict, workspace: str) -> dict:
    tables = found["tables"]
    schemas = sorted({name.split(".", 1)[0] for name in tables})
    pii = {name: [column for column, _ in columns if PII.search(column)] for name, columns in tables.items()}
    manifest = {workspace: {"allowed_schemas": schemas, "pii": {k: v for k, v in pii.items() if v},
                            "row_scope_columns": {}, "max_rows": 1000, "max_scan_rows": 50_000_000}}
    meta = {workspace: {"datasets": [], "models": []}}
    grants = {actor: {"user": True, "workspaces": {workspace: {"roles": roles}}} for actor, roles in LOCAL_USERS.items()}
    grants |= {actor: {"workspaces": {workspace: {"roles": roles}}} for actor, roles in SERVICES.items()}
    return {"manifest": manifest, "meta": meta, "grants": grants, "schemas": schemas, "pii": manifest[workspace]["pii"]}


def write(out: Path, url: str, config: dict, signup: str | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    (out / "workspaces.json").write_text(json.dumps(config["manifest"], indent=2))
    (out / "catalog-meta.json").write_text(json.dumps(config["meta"], indent=2))
    (out / "grants.json").write_text(json.dumps(config["grants"], indent=2))
    env = {"SYNAPSEIQ_WAREHOUSE_URL": url, "SYNAPSEIQ_WAREHOUSE_SCHEMAS": ",".join(config["schemas"]),
           "SYNAPSEIQ_WORKSPACES_FILE": str((out / "workspaces.json").resolve()),
           "SYNAPSEIQ_FIXTURE_CATALOG": str((out / "catalog-meta.json").resolve()),
           "SYNAPSEIQ_GRANTS_JSON": json.dumps(config["grants"], separators=(",", ":"))}
    if signup is not None:  # self-serve accounts: email sign-up instead of the fixture sign-ins
        workspace = next(iter(config["manifest"]))
        env |= {"SYNAPSEIQ_UI_AUTH": "local", "CHAINLIT_AUTH_SECRET": secrets.token_urlsafe(48),
                "SYNAPSEIQ_SIGNUP_WORKSPACES": json.dumps({workspace: {"roles": ["reader", "sql", "analyst"]}}),
                "SYNAPSEIQ_SIGNUP_DOMAINS": signup}
    (out / "connect.env").write_text("".join(f"{key}={json.dumps(value)}\n" for key, value in env.items()))
    os.chmod(out / "connect.env", 0o600)  # holds the database URL
    return env


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("url", help="postgresql://user[:password]@host[:port]/database (use a read-only role)")
    parser.add_argument("--workspace", help="workspace id (default: the database name)")
    parser.add_argument("--schemas", help="comma-separated schemas (default: every non-system schema)")
    parser.add_argument("--out", type=Path, help="output folder (default .synapseiq/connect/<workspace>)")
    parser.add_argument("--port-base", type=int, default=8260)
    parser.add_argument("--signup", nargs="?", const="", metavar="DOMAINS",
                        help="open email sign-up (optionally only for these comma-separated domains); "
                             "the first account becomes the owner")
    parser.add_argument("--no-start", action="store_true", help="only write the configuration")
    args = parser.parse_args(argv)
    if not args.url.startswith(("postgresql://", "postgres://")):
        parser.error("URL must start with postgresql://")
    workspace = workspace_id(args.url, args.workspace)
    found = inspect(args.url, [s.strip() for s in args.schemas.split(",")] if args.schemas else None)
    if not found["tables"]:
        print("No tables found. Check --schemas and that the role can read information_schema.", file=sys.stderr)
        return 2
    config = configure(args.url, found, workspace)
    out = args.out or ROOT / ".synapseiq/connect" / workspace
    env = write(out, args.url, config, args.signup)
    print(f"Workspace '{workspace}': {len(found['tables'])} tables in {', '.join(config['schemas'])} (role {found['user']}).")
    for name, columns in config["pii"].items():
        print(f"  PII withheld  {name}: {', '.join(columns)}")
    if found["writable"]:
        print(f"  WARNING: role '{found['user']}' can write to {len(found['writable'])} table(s). SynapseIQ only reads, "
              "inside READ ONLY transactions, but a read-only role is safer:\n"
              f"    CREATE ROLE synapseiq_reader LOGIN PASSWORD '...'; GRANT USAGE ON SCHEMA {config['schemas'][0]} TO synapseiq_reader;\n"
              f"    GRANT SELECT ON ALL TABLES IN SCHEMA {config['schemas'][0]} TO synapseiq_reader;")
    print(f"  Config: {out}/ (edit workspaces.json to add row_scope_columns or more PII columns)")
    if args.no_start:
        return 0
    chat = args.port_base + 2
    how = ("create an account; the first one becomes the owner" if args.signup is not None
           else "sign in as analyst or reviewer, password local-demo")
    print(f"Starting SynapseIQ: http://127.0.0.1:{chat}/  ({how})")
    launcher = str(ROOT / ".venv/curator/bin/python")
    os.execvpe(launcher, [launcher, "-m", "automation.dev", "--state", str(out / "state"),
                                "--port-base", str(args.port_base)], {**os.environ, **env})


if __name__ == "__main__":
    raise SystemExit(main())
