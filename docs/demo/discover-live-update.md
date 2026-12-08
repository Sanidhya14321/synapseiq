# Live update with `synapse build --discover`

Recorded by `automation/discover_demo.sh` (Synapse CLI 0.1.9, local Auto mode, no model calls).

| | Before | After adding `GET /v1/workspaces/{workspace}/access` and running `--discover` |
|---|---|---|
| Backend source | `mcp_server/app.py` at `98f3dc1` | `mcp_server/app.py` now |
| Command | `synapse build --local --auto --endpoints "<6>"` | `synapse build --local --auto --discover --endpoints "<6>,GET …/access"` |
| Tools | `workspaces,discover,call,list_approvals,get_approval,glossary` | `workspaces,discover,my_access,call,list_approvals,get_approval,glossary` |
| Build time | 0.4 s | 0.4 s |
| Matches committed `agent/synapse_auto_server.py` | | yes |

The agent uses the new `my_access` tool straight away: ask "What can I see?" or "Why are some columns hidden?" in the
Ask view. The question is routed to `my_access` through the generated server, under the caller's own token, so the
answer differs per person (an analyst limited to the South region is told so).
