#!/usr/bin/env bash
# Regenerate agent/synapse_auto_server.py with the 2nd Brain Labs Synapse CLI.
# Synapse scans the real backend source (mcp_server/app.py), detects its FastAPI routes and
# generates the MCP server the agent uses for workspace and tool discovery, governed execution, the reviewed
# glossary and approval status. Approving stays off MCP: a reviewer decides in the web UI (separation of duties).
# Usage: automation/build_synapse_connector.sh [--check]   (--check fails if the committed file drifted)
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
stage="$(mktemp -d)"
trap 'rm -rf -- "$stage"' EXIT
# The directory name becomes the generated MCP server name.
mkdir "$stage/synapseiq_governed"
cp "$root/mcp_server/app.py" "$stage/synapseiq_governed/app.py"
cd "$stage/synapseiq_governed"
# Local Auto mode is deterministic and needs no Synapse account. CLI v0.1.9 still validates
# provider settings, so point them at a dead loopback address: any inference attempt fails.
SYNAPSE_TELEMETRY=0 SYNAPSE_LLM_PROVIDER=ollama SYNAPSE_LLM_MODEL=llama3.2 \
  SYNAPSE_LLM_BASE_URL=http://127.0.0.1:1 \
  npm exec --yes --package=@2ndbrainlabs-ai/synapse-cli@0.1.9 -- synapse build --local --auto \
  --endpoints 'GET /v1/workspaces,GET /v1/workspaces/{workspace}/tools,POST /v1/workspaces/{workspace}/tools/{name},GET /v1/workspaces/{workspace}/glossary,GET /v1/workspaces/{workspace}/approvals,GET /v1/workspaces/{workspace}/approvals/{approval_id},GET /v1/workspaces/{workspace}/access' >&2
if [[ "${1:-}" == "--check" ]]; then
  diff -u "$root/agent/synapse_auto_server.py" synapse_auto_server.py
  echo "agent/synapse_auto_server.py matches Synapse CLI output" >&2
else
  cp synapse_auto_server.py "$root/agent/synapse_auto_server.py"
fi
