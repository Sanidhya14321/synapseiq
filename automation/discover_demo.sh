#!/usr/bin/env bash
# Live update, recorded: build the Synapse connector from the backend as it was before the `access` route existed,
# add the route, run `synapse build --discover`, and show the new tool. Writes docs/demo/discover-live-update.md.
# The committed agent/synapse_auto_server.py is the "after" build (automation/build_synapse_connector.sh --check).
# Usage: automation/discover_demo.sh [BEFORE_REF]   (default: the last commit without the access route)
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
before_ref="${1:-98f3dc1}"
stage="$(mktemp -d)"; trap 'rm -rf -- "$stage"' EXIT
mkdir "$stage/synapseiq_governed"; cd "$stage/synapseiq_governed"
export SYNAPSE_TELEMETRY=0 SYNAPSE_LLM_PROVIDER=ollama SYNAPSE_LLM_MODEL=llama3.2 SYNAPSE_LLM_BASE_URL=http://127.0.0.1:1
six='GET /v1/workspaces,GET /v1/workspaces/{workspace}/tools,POST /v1/workspaces/{workspace}/tools/{name},GET /v1/workspaces/{workspace}/glossary,GET /v1/workspaces/{workspace}/approvals,GET /v1/workspaces/{workspace}/approvals/{approval_id}'
synapse() { npm exec --yes --package=@2ndbrainlabs-ai/synapse-cli@0.1.9 -- synapse "$@"; }
tools() { grep -o '@mcp.tool(name="[^"]*"' synapse_auto_server.py | cut -d'"' -f2 | paste -sd, -; }

git -C "$root" show "$before_ref:mcp_server/app.py" > app.py
t0=$(date +%s.%N); synapse build --local --auto --endpoints "$six" >/dev/null 2>&1; t1=$(date +%s.%N)
before=$(tools)
cp "$root/mcp_server/app.py" app.py                       # the new route lands in the backend
rm synapse_auto_server.py                                 # keep the same file name for the rebuilt server
t2=$(date +%s.%N); synapse build --local --auto --discover --endpoints "$six,GET /v1/workspaces/{workspace}/access" >/dev/null 2>&1; t3=$(date +%s.%N)
after=$(tools)
diff -u "$root/agent/synapse_auto_server.py" synapse_auto_server.py >/dev/null && same=yes || same=no
out="$root/docs/demo/discover-live-update.md"
cat > "$out" <<MD
# Live update with \`synapse build --discover\`

Recorded by \`automation/discover_demo.sh\` (Synapse CLI 0.1.9, local Auto mode, no model calls).

| | Before | After adding \`GET /v1/workspaces/{workspace}/access\` and running \`--discover\` |
|---|---|---|
| Backend source | \`mcp_server/app.py\` at \`$before_ref\` | \`mcp_server/app.py\` now |
| Command | \`synapse build --local --auto --endpoints "<6>"\` | \`synapse build --local --auto --discover --endpoints "<6>,GET …/access"\` |
| Tools | \`$before\` | \`$after\` |
| Build time | $(printf %.1f "$(echo "$t1-$t0"|bc)") s | $(printf %.1f "$(echo "$t3-$t2"|bc)") s |
| Matches committed \`agent/synapse_auto_server.py\` | | $same |

The agent uses the new \`my_access\` tool straight away: ask "What can I see?" or "Why are some columns hidden?" in the
Ask view. The question is routed to \`my_access\` through the generated server, under the caller's own token, so the
answer differs per person (an analyst limited to the South region is told so).
MD
cat "$out"
