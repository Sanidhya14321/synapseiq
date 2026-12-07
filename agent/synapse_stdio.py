"""Serve the 2nd Brain Labs Synapse-generated MCP server over stdio for any MCP client.

`agent/synapse_auto_server.py` is generated, unedited, by the Synapse CLI and sends no credentials of its
own. This launcher reuses the agent's connector shim so every call carries one caller's bearer token,
which keeps role, row-scope, PII, budget and approval policy enforced by the backend. External clients
(Claude Desktop, Claude Code, Cursor, MCP Inspector) then get the same six governed tools the agent uses:
`workspaces`, `discover`, `call`, `glossary`, `list_approvals` and `get_approval` (pass `approval_id` to
`call` once a reviewer has approved a paused job in the web UI). Create a read-only personal access token
for a client under Integrations → "Use SynapseIQ in your AI tools".

  SYNAPSEIQ_BACKEND_URL=http://127.0.0.1:8000 SYNAPSEIQ_TOKEN_FILE=~/.synapseiq/token \
    .venv/chat/bin/python -m agent.synapse_stdio

Fixture stacks accept the dev tokens (`dev-analyst`, `dev-south`, ...) via SYNAPSEIQ_TOKEN. Use a token
file for real tokens; the token is never logged.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import synapse_auto_server as generated
from .synapse_connector import CALLER, TARGET, _install


def token() -> str:
    path = os.environ.get("SYNAPSEIQ_TOKEN_FILE")
    value = Path(path).expanduser().read_text().strip() if path else os.environ.get("SYNAPSEIQ_TOKEN", "")
    if not value:
        raise SystemExit("Set SYNAPSEIQ_TOKEN_FILE (or SYNAPSEIQ_TOKEN for fixture dev tokens).")
    return value


def main() -> None:
    backend = os.environ.get("SYNAPSEIQ_BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
    _install()
    # Set before the server starts: request handlers inherit this context; the backend assigns a
    # correlation ID per request and uses it as the idempotency key.
    CALLER.set({"Authorization": f"Bearer {token()}"})
    TARGET.set(backend)
    print(f"synapse stdio: {generated.mcp.name} -> {backend}", file=sys.stderr)
    generated.mcp.run("stdio")


if __name__ == "__main__":
    main()
