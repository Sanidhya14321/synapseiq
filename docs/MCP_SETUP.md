# MCP setup: every server Synapse builds, and why each endpoint is exposed

SynapseIQ uses the 2nd Brain Labs Synapse CLI (v0.1.9) in four places. All four are reproducible from this repo.

| Server | Synapse mode | Built by | Tools | Who uses it |
|---|---|---|---|---|
| `synapseiq_governed` | Auto, `--local` | `automation/build_synapse_connector.sh` (CI runs `--check`) | 7 | The SynapseIQ agent (every answer), Claude/Cursor via `python -m agent.synapse_stdio` |
| `<workspace>_governed`, one per connected database | Auto, `--local`, `--discover` on rebuild | `backend/workspace_servers.py`, automatically when a database is connected | one per table + SQL + glossary | Claude/Cursor, from Data & team → Copy MCP config |
| `governed_answer` | Custom, `--local` | `automation/build_composed_tool.sh` (needs a model key) | 1 | Agents that should answer in one call (`eval/one_vs_many.py`) |
| `synapseiq_governed` (hosted) | Auto, hosted | `automation/hosted_build.sh` (needs a Synapse key) | 7 | Claude Desktop/Cursor through the official `@2ndbrainlabs-ai/synapse-mcp` runner, no Python |

`automation/smart_names.sh` reruns the first build with `--smart-names` and records the before/after names in
`docs/demo/smart-names.md`.

## 1. The agent's connector: 7 of 39 backend routes

The backend has 39 HTTP routes. Synapse finds all of them (`Detected 39 endpoints (fastapi)`); we pass seven with
`--endpoints`. The guide's advice, "expose only what the agent needs", is also our security model:

| Tool | Route | Why it is exposed |
|---|---|---|
| `workspaces` | `GET /v1/workspaces` | The agent must know which workspaces this caller may use before anything else. |
| `discover` | `GET /v1/workspaces/{workspace}/tools` | Returns only the tables, views and models this caller may use, with schemas. Planning starts here. |
| `call` | `POST /v1/workspaces/{workspace}/tools/{name}` | One governed entry point for every read and action. Role, row scope, PII, cost budget and approval are enforced behind it, so one tool covers every table without widening access. |
| `glossary` | `GET /v1/workspaces/{workspace}/glossary` | Reviewed business definitions and verified example queries: the planner uses them so "net sales" means the same thing every time. |
| `list_approvals` | `GET /v1/workspaces/{workspace}/approvals` | The agent can tell a user their job is waiting for a reviewer. |
| `get_approval` | `GET /v1/workspaces/{workspace}/approvals/{id}` | Resume a paused job once a person approved it. |
| `my_access` | `GET /v1/workspaces/{workspace}/access` | Answers "what can I see, and why is this hidden?" per caller. Added live with `synapse build --discover`, see `docs/demo/discover-live-update.md`. |

Deliberately **not** exposed:

| Route | Why not |
|---|---|
| `POST …/approvals/{id}` (decide) | Separation of duties: an agent must never approve its own action. A person approves in the web UI. |
| `POST /v1/sources`, `DELETE /v1/sources/{id}` | Connecting or removing a database is an owner decision with credentials, not an agent task. |
| `…/members`, `/v1/tokens`, `/v1/accounts/*` | Identity and access management stays with people. |
| `…/records/{kind}`, `…/events`, `…/rehearsals`, `…/subscriptions` | Internal plumbing for the Curator, release rehearsal and scheduled reports. |

Generated code sends no credentials. `agent/synapse_connector.py` swaps its `requests` for a stand-in that adds the
caller's bearer token, correlation and idempotency headers, so every call runs as the person asking.

## 2. One server per connected database

When an owner connects a database in the web app, SynapseIQ writes a small governed API description of it (one
route per table; the docstring lists measures, group-by columns, time grains, known values and withheld personal
columns) and runs `synapse build --local --auto --endpoints …` on it. The result has one clearly named tool per table,
for example `query_invoices`, which is easier for Claude or Cursor than a generic `call`. Each tool still posts to
the governed backend route, so the same policy applies.

The server grows with use: **Save as a tool** on an answer adds an argument-free tool for that question (for example `amount_by_status`), and adding a not-yet-shared table from a question adds its `query_<table>` tool. Both rebuild with `--discover`, and Data & team → Synapse activity lists every build with the tools added and removed.

Rebuild after the schema changes (Data & team → Rebuild): Synapse runs with `--discover`, rescans, and the record
lists the tools added and removed. Releasing a withheld column through an access request rebuilds automatically.
`tests/backend/test_accounts.py` covers build, rebuild with a new table, and a real call through a generated tool.

Run one from any MCP client:

```sh
SYNAPSEIQ_BACKEND_URL=http://127.0.0.1:8000 SYNAPSEIQ_TOKEN=siq_pat_… \
  .venv/chat/bin/python -m agent.synapse_stdio --server .synapseiq/app/synapse_servers/<workspace>/synapse_auto_server.py
```

## 3. One composed tool (Custom mode)

`composed/answer_pipeline.py` holds five small functions: `list_governed_tools`, `plan_question`,
`run_governed_tool`, `verify_result`, `answer_receipt`. Custom mode composes them into `governed_answer(question,
workspace)`, which is read-only by design: action requests return `action_not_supported`, ambiguous questions return
a clarification, and every answer carries a receipt (tool, arguments, policy, row digest).

```sh
GEMINI_API_KEY=… GEMINI_API_KEY_2=… GROQ_API_KEY=… GROQ_API_KEY_2=… automation/build_composed_tool.sh
SYNAPSEIQ_BENCH_PAUSE=4 .venv/chat/bin/python -m eval.one_vs_many --runs 3   # same keys; pause respects free-tier limits
```

The comparison (correct answers, unsafe attempts, tool calls and tokens, one tool vs the same four functions as
separate tools) is written to `eval/results/one_vs_many.md`.

## 4. Hosted

```sh
SYNAPSE_API_KEY=… PUBLIC_BACKEND_URL=https://… automation/hosted_build.sh
```

Paste the snippet Synapse prints into the client. Rebuilds keep the same server id.

## What leaves the machine

Local Auto builds (sections 1 and 2) call no model and send nothing to Synapse. `--smart-names` and Custom mode send
function source to the model provider in the key chain (Gemini, then Groq). Hosted builds send route names and docstrings to Synapse. Data
never goes through Synapse: generated tools call the SynapseIQ backend directly.
