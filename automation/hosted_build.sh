#!/usr/bin/env bash
# Hosted Synapse build: the config is saved to your Synapse account and served by the official
# @2ndbrainlabs-ai/synapse-mcp runner via npx, so Claude Desktop or Cursor connect with no Python setup.
# Needs: a Synapse API key (https://synapse console, `synapse init` once) and a backend URL the runner can reach
# (for a demo: a tunnel such as `cloudflared tunnel --url http://127.0.0.1:8000`).
#   SYNAPSE_API_KEY=... PUBLIC_BACKEND_URL=https://... automation/hosted_build.sh
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Fall back to the repo's ignored .env for these two values only.
for name in SYNAPSE_API_KEY PUBLIC_BACKEND_URL; do
  if [ -z "${!name:-}" ] && [ -f "$root/.env" ]; then
    value=$(grep -E "^(export )?$name=" "$root/.env" | tail -1 | cut -d= -f2- | sed -e 's/ #.*//' -e "s/^[\"']//" -e "s/[\"']\$//")
    [ -n "$value" ] && export "$name=$value"
  fi
done
: "${PUBLIC_BACKEND_URL:?Set PUBLIC_BACKEND_URL to a URL that reaches the SynapseIQ backend}"
synapse() { npm exec --yes --package=@2ndbrainlabs-ai/synapse-cli@0.1.9 -- synapse "$@"; }
endpoints=$(grep -o "\-\-endpoints '[^']*'" "$root/automation/build_synapse_connector.sh" | cut -d"'" -f2)
work="$root/.synapseiq/hosted/synapseiq_governed"; mkdir -p "$work"; cp "$root/mcp_server/app.py" "$work/app.py"
cd "$work"
[[ -f .synapse/config.json ]] || synapse init
synapse build --auto --server-name synapseiq_governed --endpoints "$endpoints"
synapse info
cat <<MSG

Paste the JSON snippet printed above into your MCP client, then add to its "env":
  "ENDPOINT_BASE_URL": "$PUBLIC_BACKEND_URL",  "Authorization": "Bearer <personal access token from Integrations>"
Headers are sent as \${ENV} placeholders; the token stays in your client's environment.
MSG
