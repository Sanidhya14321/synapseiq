# SynapseIQ analyst and administrator experience

The app starts with `python -m ui.serve` from the repository root. The default
listener is loopback port 8002. `/` is the web workspace and `/chat/` is the Chainlit UI. `/health` checks
the app process. The delegated bearer API is documented in
[agent/CONTRACT.md](../agent/CONTRACT.md). Build the container with the repository
root as the build context.

## Chainlit synthetic demo

1. Run `make setup` then `make dev` in separate terminal sessions as needed.
   Open `http://127.0.0.1:8002/chat/`. With the default local profile, enter
   `analyst`, `south`, `operator`, `reviewer`, or `federated` in the sign-in form.
   Use `SYNAPSEIQ_FIXTURE_UI_PASSWORD`, which defaults to `local-demo` in the
   integrated launcher. Only use this profile with the synthetic backend.
2. Open **Explore catalog**. Ask “How many orders are there?” then expand
   **SQL 1** and inspect the source. For a period chart, ask “Return rate by
   category in November vs October 2026?” Dataset changes register live and are
   visible in **Recent activity**, the MCP catalog and the next question.
3. Sign in as `south` and repeat the count, then ask “Show all customer emails.”
   Scope and column restrictions are provided by the backend. Open a fresh
   browser profile to maintain several demo identities at once.
4. Ask “What is the return probability for a South Electronics order amount of
   240?” As `operator`, ask “Check drift for curated.order_facts.” Share the
   approval ID with `reviewer`, who can open `/approval <id>` and decide. The
   requester selects **Check decision**, then asks “Job status <job ID>.” Repeat
   and decline to see the alternative outcome.
5. Use **Helpful**, **Needs work**, or **Correct this** on a completed answer.
   `/contribute on` opts subsequent questions and eligible corrections into
   Curator processing until changed with `/contribute off` or the chat restarts.
6. With contribution enabled, leave corrective feedback on two questions about
   net revenue after refunds. As `reviewer`, open **Curator review** or
   `/admin retail`. Select **Run Curator**, open the proposal definition,
   and approve or reject. A published
   proposal shows its revision and evaluation history. **Roll back version**
   requests another governed, evaluated change. Live asynchronous requests
   expose **Check operation** until the operation finishes.
7. As `federated`, try `/compare retail warehouse | Count orders`. Each
   workspace produces its own scoped result and source, with one correlation
   ID across both calls. `/workspace` lists available IDs and
   `/workspace <id>` selects one for subsequent questions.
8. Ask as an authorized operator to “Draft a daily retail refresh pipeline at
   08:30 IST” or “Write back order 1001 in South as reviewed.” The available
   operation schemas and the current workspace policy determine eligibility.
   A draft means template validation. Publishing and enabling are separate
   governed actions. Use **Catalog** to inspect the actual operations offered.
9. **Power BI project** exports the answer as a PBIP archive. Open
   `SynapseIQ.pbip` in Power BI Desktop and select **Refresh**. Scheduled digests
   and anomaly notices appear in **Recent activity** when Agent 4 runs their
   orchestration. Reviewers can also use `/digest` or `/anomaly` for an on-demand run.

Keep the recovery code shown at the top of a conversation. Use `/resume <code>`
under the same identity to restore the latest answer or a checkpointed approval.
Browser message history and pending work use distinct stores. Recovery reads
the governed checkpoint, and authorization stays scoped to the signed-in actor.

## Live startup

- Provide `SYNAPSEIQ_MODE=live`, `SYNAPSEIQ_UI_AUTH=entra`,
  `SYNAPSEIQ_BACKEND_URL`, `SYNAPSEIQ_CURATOR_URL`,
  `SYNAPSEIQ_CHAT_STATE` and a strong, random `CHAINLIT_AUTH_SECRET`.
- For the OAuth client, set `OAUTH_AZURE_AD_CLIENT_ID`,
  `OAUTH_AZURE_AD_CLIENT_SECRET`, `OAUTH_AZURE_AD_TENANT_ID`, and
  `OAUTH_AZURE_AD_SCOPES`. Request the backend API scope, for example
  `api://<api-app-id>/access_as_user`, and configure the registered HTTPS
  origin as `CHAINLIT_URL=https://<chat-host>` and register the callback at `/chat/auth/oauth/azure-ad/callback`.
- Match Agent 2's JWT settings with `SYNAPSEIQ_ENTRA_TENANT`,
  `SYNAPSEIQ_ENTRA_AUDIENCE` and `SYNAPSEIQ_ENTRA_USER_SCOPE` (default
  `access_as_user`). The token must be a v2 delegated access token for the
  backend. Chainlit's built-in Entra flow normally fetches a Graph token.
  This app validates a backend-audience token because the governed service
  must receive that token unchanged for on-behalf-of execution.
- Set `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` and optionally
  `AZURE_OPENAI_API_VERSION`. Grant the workload Azure OpenAI inference access
  for `DefaultAzureCredential`. The planner receives authorized tool schemas
  and glossary entries. Answer rendering uses tool results directly.
- Run one active chat replica with a durable, access-controlled path at
  `SYNAPSEIQ_CHAT_STATE`. Approval and question state is durable. The OAuth
  assertion is only in server memory and expires. Reauthenticate after a
  process restart and recover a conversation with its code.
- See [channel prerequisites and smoke checks](../integrations/CONTRACT.md) and
  the [integrated deployment handoff](../docs/deployment.md). Keep secrets in
  the deployment secret store, and use authorized staging identities and plans.

## Verification

```sh
make setup
.venv/chat/bin/python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/experience
# In another terminal, start a fresh fixture stack on the standard ports.
.venv/curator/bin/python -m automation.dev --state "$(mktemp -d)/synapseiq-fixture"
# Run these checks from the original terminal.
SYNAPSEIQ_RUN_EXPERIENCE_HTTP=1 .venv/chat/bin/python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/experience
npm install --prefix ui/.state/browser --no-save playwright
SYNAPSEIQ_BROWSER_ADMIN=1 node tests/experience/browser_smoke.cjs
make test-e2e
```

The integrated HTTP test defaults to ports 8000 and 8002, and the browser test
uses local Google Chrome. Use `SYNAPSEIQ_TEST_BACKEND_URL` and
`SYNAPSEIQ_CHAT_URL` to point at an isolated fixture stack. Direct fixture tests
supply synthetic adapters. The HTTP and browser checks use real HTTP, MCP,
LangGraph, Chainlit, Curator and the fixture backend. Hosted Entra authorization,
Azure OpenAI, Synapse data execution and external channel delivery require the
live prerequisites.

The last isolated run passed 10 experience tests. The browser journey also
passed sign-in, table rendering, feedback, PBIP download, drift decline,
and a Curator approval with a displayed candidate evaluation. Microsoft’s
report authoring CLI returned zero errors and zero warnings for the extracted
PBIP. The deterministic planner’s retail joins were exercised on the
fixture backend. The Azure planner and local fixture planner use different
planning implementations.
## Web workspace

Run `make dev` from the repository root and open `http://127.0.0.1:8002/`. The web routes in `ui/web.py` use the same authenticated LangGraph, MCP, and Curator services as Chainlit. Buildless frontend assets are in `ui/web/`. The design intent (voice, palette, type, layout) is written at the top of `ui/web/site.css`: paper and ink with one yellow accent, self-hosted Manrope, tabular figures, and dark mode from the system setting. Deployments with Entra ID serve the same site with Entra sign-in. The user’s delegated token remains server-side.

| Page | Supported features |
| --- | --- |
| Overview | Workspace switching, live catalog and operation counts, recent activity, links to data and chat |
| Ask Synapse | Scoped questions, planner-checked starter and follow-up questions, automatic/typed/SQL modes, result tables and charts, CSV export, plain-English SQL explanations, pinned answers on the Overview with change attribution on re-run (definition, query, access or data), SQL and lineage, answer feedback, save as verified query, Curator opt-in, conversation recovery, workspace comparison and Power BI project export |
| Data catalog | Search and schema filters, dataset columns, freshness and lineage, data preview, business glossary, explicit read-only SQL |
| Models | Registered versions, inline prediction, batch scoring, and drift checks based on the workspace tool schema |
| Pipelines & jobs | Run published pipelines, submit Spark jobs, rescore or retrain where configured, author approved templates, request write-back, and check job status |
| Approvals | Requester history, role-scoped reviewer queue, approve or decline, and requester resume |
| Curator | Run on demand, stage and download semantic packs, review or roll back proposals, inspect evaluation history, and run the digest or anomaly workflow |
| Activity | Dataset onboarding and schema changes, model drift, Curator and digest events, and an auditor-only trail |
| Integrations | Teams, Power BI, and ServiceNow configuration status, Power BI project export, and ServiceNow decision reconciliation with an authorized reviewer |

Files received by Synapse, Fabric catalogs, Purview lineage, recurring Synapse jobs, Teams installation, and hosted Power BI publishing keep their existing Azure and tenant configuration. Use the [deployment guide](../docs/deployment.md) and [integration contract](../integrations/CONTRACT.md) for those prerequisites.

With the fixture stack running and Playwright installed, run `make test-web`. For a stack on alternate ports, set `SYNAPSEIQ_CHAT_URL` and `SYNAPSEIQ_TEST_BACKEND_URL`. To capture desktop and mobile screenshots, set `SYNAPSEIQ_WEB_SCREENSHOTS` to an existing directory. Use a disposable fixture workspace because the smoke test records feedback, runs a job, and reviews a proposal.

