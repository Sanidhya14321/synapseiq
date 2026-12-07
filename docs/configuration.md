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

## Live (Azure) deployment: accounts you need

| Account or service | Used for | Required? |
| --- | --- | --- |
| Azure subscription with rights to create a resource group (Owner or Contributor + User Access Administrator) | Synapse, Postgres, Container Apps, Key Vault, Event Grid, Functions | yes |
| Microsoft Entra ID tenant, with an admin who can register apps and grant consent | user sign-in, on-behalf-of (OBO) tokens, service audiences | yes |
| Azure OpenAI access, with a chat deployment and an embeddings deployment | live planner (`AzurePlanner`), Curator proposals | yes |
| Azure Machine Learning workspace | registered models for scoring and drift tools | if you expose models |
| Microsoft Purview / Fabric | lineage and catalog mappings | optional |
| Microsoft Teams (Bot registration + OAuth connection) | Teams channel | optional |
| Power BI workspace | hosted publishing (the project file export works without it) | optional |
| ServiceNow instance + API token | approval reconciliation | optional |

## Environment variables by service (Azure profile)

Keep secrets in Key Vault or a secure file mount, never in the repo. Put the deployment parameters file (`SYNAPSEIQ_ARM_PARAMETERS`, based on `infra/main.example.bicepparam`) **outside** the repository.

**Deploy-time** (`automation/deploy.sh`): `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `SYNAPSEIQ_ARM_PARAMETERS`. The Bicep parameters include `prefix`, `entraAdminName`/`entraAdminObjectId`, `postgresAdminPassword`, `workspaceSqlPassword`, the notifier/catalog audiences and caller object IDs, and the `chatModel`/`chatVersion`/`chatDeploymentSku` for Azure OpenAI.

**Backend / MCP**

| Variable | Meaning |
| --- | --- |
| `SYNAPSEIQ_PROFILE=azure` | switch off fixture adapters (default `fixture`) |
| `SYNAPSEIQ_DATABASE_URL` | Postgres URI for records, audit and checkpoints |
| `SYNAPSEIQ_WORKSPACES_FILE` / `SYNAPSEIQ_WORKSPACES_JSON` | workspace → Synapse/Fabric/Purview mapping |
| `SYNAPSEIQ_GRANTS_JSON` | role and row-scope grants per principal |
| `SYNAPSEIQ_ENTRA_TENANT`, `SYNAPSEIQ_ENTRA_AUDIENCE` | token validation |
| `SYNAPSEIQ_OBO_CLIENT_ID`, `SYNAPSEIQ_OBO_CLIENT_SECRET` | on-behalf-of exchange to Synapse (**secret**) |
| `SYNAPSEIQ_MANAGED_IDENTITY_CLIENT_ID`, `SYNAPSEIQ_SQL_WORKLOAD_MI_CLIENT_ID` | managed identities |
| `SYNAPSEIQ_EVENT_HMAC_JSON` | per-workspace HMAC secrets for inbound events (**secret**) |
| `SYNAPSEIQ_POLL_SECONDS` (300), `SYNAPSEIQ_MIGRATE` (1) | polling interval; run DB migrations at start |

**Chat / web**

| Variable | Meaning |
| --- | --- |
| `SYNAPSEIQ_MODE=live`, `SYNAPSEIQ_UI_AUTH=entra` | live planner and Entra sign-in |
| `SYNAPSEIQ_BACKEND_URL`, `SYNAPSEIQ_CURATOR_URL` | service URLs |
| `CHAINLIT_AUTH_SECRET` | session signing, ≥32 bytes (**secret**) |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_VERSION` | planner model |
| `SYNAPSEIQ_PLANNER` (`demo` in local mode, else `azure`) | `demo`: deterministic planner; `azure`: Azure OpenAI; `openai`: any OpenAI-compatible endpoint |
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
| `BACKEND_URL`, `CHAT_URL`, `CURATOR_URL`, `SYNAPSE_FUNCTION_URL` | service URLs |
| `BACKEND_AUDIENCE`, `SYNAPSE_AUDIENCE`, `CURATOR_ENTRA_TENANT`, `CURATOR_AUDIENCE` | token audiences |
| `CURATOR_AUTOMATION_OIDS`, `CURATOR_AUTOMATION_WORKSPACES` | which principals and workspaces may automate |
| `CURATOR_OPENAI_ENDPOINT`, `CURATOR_EMBEDDINGS_DEPLOYMENT`, `CURATOR_CHAT_DEPLOYMENT` | proposal generation |
| `EVAL_TOKEN_FILE`, `EVAL_SUITE_PATH` | evaluator identity (read-only mount) and golden suite |
| `AUTOMATION_RULES_FILE`, `AUTOMATION_READER_TOKEN_FILE` | anomaly rules and reader identity |
| `CURATOR_REPORT_SECONDS` (60, `0` disables) | scheduled-report trigger interval |
| `CURATOR_LOCK_TTL_SECONDS` (900), `CURATOR_EVAL_SCOPE` (`full` disables scoping), `EVAL_RATE_LIMIT_RETRIES` (2), `CURATOR_SLOW_THRESHOLD_MS` (8000), `CURATOR_SPARK_TIMEOUT_SECONDS` | tuning |

**Live verification** (`make live-check`): `LIVE_WORKSPACE_ID`, `LIVE_ALLOW_SYNTHETIC_MUTATIONS`, `LIVE_SYNAPSE_NAME`, `LIVE_LAKE_ACCOUNT`, `LIVE_OTHER_WORKSPACE_ID`, and the token files `LIVE_OTHER_WORKSPACE_TOKEN_FILE`, `LIVE_OPERATOR_TOKEN_FILE`, `LIVE_REVIEWER_TOKEN_FILE`. See [deployment](deployment.md#operator-checks).

`.env.example` at the repository root holds the fixture defaults, plus these live variables commented out.
