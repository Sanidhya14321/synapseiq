# Configuration and accounts

## Running locally needs nothing

The fixture stack (`make dev`, `make container-up`, CI) needs **no sign-ups, cloud accounts, API keys or env vars**. It uses synthetic SQLite data, stub scoring and job adapters, a deterministic planner and a fixture login (password `local-demo`). The launcher generates its own session secret and local tokens.

| Tool | Why | Required? |
| --- | --- | --- |
| Python 3.12 + [uv](https://docs.astral.sh/uv/) + Make | all services | yes |
| Node 20+ and `npx playwright install chromium` | `make test-web` browser smoke | for UI tests |
| Apple `container` 1.7+ (macOS) or Docker + Compose v2 | containerised stack | optional |
| GitHub account | push and CI | only to contribute |
| Node 20+ (`npx` downloads `@2ndbrainlabs-ai/synapse-cli@0.1.9`) | `automation/build_synapse_connector.sh` regenerates or checks the Synapse connector; **no Synapse account or key needed** (local Auto mode) | only to regenerate |

Optional local overrides: `PORT_BASE` (default 8000; launcher and containers), `CHAINLIT_AUTH_SECRET` (**required for `docker compose`**; e.g. `openssl rand -hex 32`), `SYNAPSEIQ_FIXTURE_UI_PASSWORD`, and the test URLs `BACKEND_URL`, `CURATOR_URL`, `CHAT_URL`, `SYNAPSEIQ_CHAT_URL`, `SYNAPSEIQ_TEST_BACKEND_URL` for a stack on non-default ports.

## Production: accounts you need

| Account or service | Used for | Required? |
| --- | --- | --- |
| PostgreSQL 15+ (any host or managed service) with a read-only role | the warehouse (`SYNAPSEIQ_WAREHOUSE_URL`) and the application store | yes; `make connect URL=…` generates the warehouse configuration |
| An OCI registry and a container platform | running the three service images (`automation/release.sh`) | yes |
| Identity provider: Microsoft Entra ID (`SYNAPSEIQ_PROFILE=azure`) | user sign-in and service audiences | yes, outside fixture mode |
| LLM endpoint: Ollama/vLLM/LM Studio, OpenAI-compatible API, or Azure OpenAI | the planner (the deterministic planner needs none) | recommended |
| Node 20+ | regenerating the 2nd Brain Labs Synapse server (no Synapse account needed) | for development |
| Microsoft Teams (Bot registration + OAuth connection) | Teams channel | optional |
| Power BI workspace | hosted publishing (the project file export works without it) | optional |
| ServiceNow instance + API token | approval reconciliation | optional |

## Environment variables by service (production)

Keep secrets in your platform's secret store or a secure file mount, never in the repo.

**Backend / MCP**

| Variable | Meaning |
| --- | --- |
| `SYNAPSEIQ_UI_AUTH=local` | Email and password accounts on the sign-in page (needs `SYNAPSEIQ_SIGNUP_WORKSPACES`; `make connect … SIGNUP=` sets both) |
| `SYNAPSEIQ_ACCOUNTS=1` | Enable self-serve accounts even with no sign-up workspaces (`make app` sets it) |
| `SYNAPSEIQ_DATA_KEY` | Fernet key that encrypts connected database URLs; default a 0600 `data.key` beside the SQLite store (set it explicitly with a Postgres store) |
| `GEMINI_API_KEY`, `GEMINI_API_KEY_2`, `GROQ_API_KEY`, `GROQ_API_KEY_2` (or `<NAME>_FILE`) | Free-tier LLM key chain, tried in this order (`agent/llm_chain.py`). The chain planner runs when `SYNAPSEIQ_DOTENV=1` (set by `make app`) or `SYNAPSEIQ_PLANNER=chain`; a key alone does not switch it, because Chainlit loads `.env` into every chat process. Rate-limited keys rest for their Retry-After; if every key fails, the planner falls back to the deterministic one. The same chain drives `eval/one_vs_many.py` and Synapse model builds (`automation/synapse_chain.py`) |
| `SYNAPSEIQ_DOTENV` | `1` also reads the key and model variables above from the repo's ignored `.env` (shell values win). Set by `make app`, `eval/one_vs_many.py` and `automation/synapse_chain.py`; unset for tests, `make dev` and `make evaluate`. Template: `.env.example` |
| `SYNAPSEIQ_CHAIN_RULES` | `0` turns off the chain planner's deterministic fast path (to measure the LLM alone). Default on |
| `SYNAPSEIQ_GROQ_REASONING` | Reasoning effort for Groq `gpt-oss` models (default `low`, saves hidden reasoning tokens) |
| `SYNAPSEIQ_GEMINI_MODEL`, `SYNAPSEIQ_GROQ_MODEL` | Free-tier models for the chain (defaults `gemini-3.5-flash-lite`, `openai/gpt-oss-120b`) |
| `SYNAPSEIQ_SYNAPSE_BUILD` | `1` (default) builds a Synapse MCP server for each connected database when Node.js is available; `0` turns it off |
| `SYNAPSEIQ_SYNAPSE_CLI` | npm package spec for those builds (default `@2ndbrainlabs-ai/synapse-cli@0.1.9`) |
| `SYNAPSEIQ_SYNAPSE_SERVERS_DIR` | Where per-database servers are written (default `synapse_servers/` beside the SQLite store) |
| `SYNAPSEIQ_VOICE`, `SYNAPSEIQ_VOICE_RATE` | macOS voice and rate for `automation/narrate.py` (default Samantha, 185) |
| `SYNAPSEIQ_MAX_SOURCES_PER_USER` | Databases one person may connect (default 5) |
| `SYNAPSEIQ_SIGNUP_WORKSPACES` | JSON `{"<workspace>": {"roles": [...], "row_scopes": {...}}}`: the workspaces sign-up opens and the roles new accounts get |
| `SYNAPSEIQ_SIGNUP_DOMAINS` | Comma-separated email domains allowed to sign up (empty: any) |
| `SYNAPSEIQ_PROFILE=azure` | Entra ID identity instead of fixture tokens (default `fixture`); requires `SYNAPSEIQ_WAREHOUSE_URL` |
| `SYNAPSEIQ_WAREHOUSE_URL` | PostgreSQL warehouse, read-only role (`SYNAPSEIQ_WAREHOUSE_SCHEMAS`, `SYNAPSEIQ_WAREHOUSE_TIMEOUT_MS`) |
| `SYNAPSEIQ_DATABASE_URL` | Postgres URI for records, audit and checkpoints |
| `SYNAPSEIQ_WORKSPACES_FILE` / `SYNAPSEIQ_WORKSPACES_JSON` | workspace manifest: PII, row scope, scan ceiling, protected views |
| `SYNAPSEIQ_GRANTS_JSON` | role and row-scope grants per principal |
| `SYNAPSEIQ_ENTRA_TENANT`, `SYNAPSEIQ_ENTRA_AUDIENCE` | token validation |
| `SYNAPSEIQ_EVENT_HMAC_JSON` | per-workspace HMAC secrets for inbound events (**secret**) |
| `SYNAPSEIQ_POLL_SECONDS` (300), `SYNAPSEIQ_MIGRATE` (1) | polling interval; run DB migrations at start |

**Chat / web**

| Variable | Meaning |
| --- | --- |
| `SYNAPSEIQ_MODE=live`, `SYNAPSEIQ_UI_AUTH=entra` | live planner and Entra sign-in |
| `SYNAPSEIQ_BACKEND_URL`, `SYNAPSEIQ_CURATOR_URL` | service URLs |
| `CHAINLIT_AUTH_SECRET` | session signing, ≥32 bytes (**secret**) |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_VERSION` | planner model |
| `SYNAPSEIQ_PLANNER` (`openai` if `SYNAPSEIQ_LLM_MODEL` is set, else `demo` locally, else `azure`) | `demo`: deterministic planner; `azure`: Azure OpenAI; `openai`: any OpenAI-compatible endpoint |
| `SYNAPSEIQ_LLM_MODEL`, `SYNAPSEIQ_LLM_BASE_URL` (`http://127.0.0.1:11434/v1`), `SYNAPSEIQ_LLM_API_KEY`, `SYNAPSEIQ_LLM_TIMEOUT` (60) | model for `SYNAPSEIQ_PLANNER=openai` (Ollama, LM Studio, vLLM, OpenAI) |
| `SYNAPSEIQ_TOKEN_FILE` / `SYNAPSEIQ_TOKEN`, `SYNAPSEIQ_BACKEND_URL` | caller and backend for the stdio Synapse server, `python -m agent.synapse_stdio` |
| `OAUTH_AZURE_AD_CLIENT_ID`, `OAUTH_AZURE_AD_CLIENT_SECRET`, `OAUTH_AZURE_AD_TENANT_ID`, `OAUTH_AZURE_AD_SCOPES` | Chainlit Entra OAuth (**secret**) |
| `SYNAPSEIQ_ENTRA_USER_SCOPE` | delegated scope requested for users |
| `SYNAPSEIQ_CHAT_STATE` | checkpoint path (single replica unless distributed) |
| `SYNAPSEIQ_TOOL_TRANSPORT` (`synapse`) | `synapse`: tools go through the 2nd Brain Labs Synapse-generated MCP server; `mcp`: native backend MCP |
| `SYNAPSEIQ_EXAMPLE_MATCH` (0.8) | verified-query reuse threshold |
| `SYNAPSEIQ_TEAMS_CLIENT_ID`, `SYNAPSEIQ_TEAMS_CLIENT_SECRET`, `SYNAPSEIQ_TEAMS_CONNECTION` | Teams bot (optional, **secret**) |
| `SYNAPSEIQ_POWERBI_MAPPINGS_JSON` | Power BI mapping (optional) |
| `SYNAPSEIQ_SERVICENOW_INSTANCE`, `SYNAPSEIQ_SERVICENOW_TOKEN`, `SYNAPSEIQ_SERVICENOW_APPROVAL_TABLE` | ServiceNow (optional, **secret**) |
| `SYNAPSEIQ_CHANNEL_DELIVERY_OID`, `SYNAPSEIQ_CHANNEL_DELIVERY_AUDIENCE` | proactive channel delivery identity |

**Curator**

| Variable | Meaning |
| --- | --- |
| `BACKEND_URL`, `CHAT_URL`, `CURATOR_URL` | service URLs (`SYNAPSE_FUNCTION_URL` only for an external view publisher; unset = governed backend events) |
| `BACKEND_AUDIENCE`, `SYNAPSE_AUDIENCE`, `CURATOR_ENTRA_TENANT`, `CURATOR_AUDIENCE` | token audiences |
| `CURATOR_AUTOMATION_OIDS`, `CURATOR_AUTOMATION_WORKSPACES` | which principals and workspaces may automate |
| `CURATOR_OPENAI_ENDPOINT`, `CURATOR_EMBEDDINGS_DEPLOYMENT`, `CURATOR_CHAT_DEPLOYMENT` | proposal generation |
| `EVAL_TOKEN_FILE`, `EVAL_SUITE_PATH` | evaluator identity (read-only mount) and golden suite |
| `AUTOMATION_RULES_FILE`, `AUTOMATION_READER_TOKEN_FILE` | anomaly rules and reader identity |
| `CURATOR_REPORT_SECONDS` (60, `0` disables) | scheduled-report trigger interval |
| `CURATOR_LOCK_TTL_SECONDS` (900), `CURATOR_EVAL_SCOPE` (`full` disables scoping), `EVAL_RATE_LIMIT_RETRIES` (2), `CURATOR_SLOW_THRESHOLD_MS` (8000), `CURATOR_SPARK_TIMEOUT_SECONDS` | tuning |

**Live verification** (`make live-check`): `LIVE_WORKSPACE_ID`, `LIVE_ALLOW_SYNTHETIC_MUTATIONS`, `LIVE_SYNAPSE_NAME`, `LIVE_LAKE_ACCOUNT`, `LIVE_OTHER_WORKSPACE_ID`, and the token files `LIVE_OTHER_WORKSPACE_TOKEN_FILE`, `LIVE_OPERATOR_TOKEN_FILE`, `LIVE_REVIEWER_TOKEN_FILE`. See [deployment](deployment.md#operator-checks).

`.env.example` at the repository root holds the fixture defaults, plus these live variables commented out.
