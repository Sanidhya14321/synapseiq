# Changelog

Notable changes. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).






## Unreleased: datasets verified on real data

- `make datasets-check`: 32 end-to-end checks on real data (Chinook, World Bank, Palmer Penguins) against SQL and pandas ground truth.
- CSV import treats `NA`, `N/A`, `null`, `NaN`, `?` and `-` as missing. Before, R/pandas exports turned numeric columns into text.
- ML-ready numbers are rounded to 6 decimals (they were 17-digit floats), in the table and in the pandas recipe.
- Merge preview warns when the joined table repeats key values (for example one row per year), with the resulting row count.
- Prepare card offers "What should the model predict?" choices. CSV upload on the Datasets page ends with next steps. Years and IDs show without thousands separators. Fixed a page error after uploading a file.

## Unreleased: closing the gaps

- Follow-up questions: "only Brazil", "by year instead", "top 5" and "what about Canada" expand from the last answered question (`agent/followup.py`). Each answer shows "Understood as: …" and one-click follow-up chips.
- Readable answers no longer treat ID columns as measurements (fixes "Sales Support Agent has the highest employee id"). Rows that share a name get "#id".
- Overview: a "This database" or "This dataset" panel (tables, withheld columns, Synapse tools, saved tools) and recent conversations to pick up.
- Models and Pipelines & jobs are hidden in database-only workspaces, where they'd be empty.
- Curator page opens with its four-step flow: feedback, proposal, test, review.

## Unreleased: UX pass

- Datasets page: a 4-step merge builder (pick tables from any owned databases → pick columns or summarise per key → join or stack, choose the key → preview), ending with next steps (ask, prepare for ML, download CSV). Tabs for builder, describe in words, CSV upload and your datasets.
- Tabs on Data & team (Databases, Synapse server & saved tools, What's protected, Team) instead of one long page; the save-tool message says where the tool lives.
- "How it works" page: what each page (Curator, Approvals, Models, …) is for and who uses it, and how a question becomes an answer.
- Ask: compact header, collapsible history, Summarize in each conversation's menu, text answers by default.

## Unreleased: datasets (combine databases, CSV, ML preparation)

- Combine tables from databases you own into a new dataset by asking in the chat. Inputs can be filtered or aggregated; they're joined on keys or stacked (union), and get a new surrogate key or a checked natural key. The model fills a spec; the server validates every name against your access, refuses personal columns, writes the SQL, and previews row counts and join match rates first. See `backend/datasets.py`, `agent/dataset_planner.py` and `docs/datasets.md`.
- Each dataset is built in a managed database (`SYNAPSEIQ_DERIVED_URL`, set by `make app`), becomes a workspace you own, and gets its own 2nd Brain Labs Synapse MCP server.
- Prepare for ML: a column profile and an explained recipe (drop, fill, cap, scale, one-hot, date parts, de-duplicate, train/test split) produce `<table>_ml`. The fitted recipe downloads as pandas code.
- CSV: upload a spreadsheet as a dataset; download any owned table as CSV without personal columns.
- New Datasets page and chat commands (`combine …`, `prepare … for ML predicting …`, `upload a csv`, `show my datasets`, `download the table as csv`).
- Personal-data detection now also withholds `fax` and postal-code columns.
- Real-world case: World Bank population as a second database. The Chinook story is now 17 checks, including the dataset build, ML preparation and asking the new dataset.

## Unreleased: the dashboard from the chat, and a workspace knowledge page

- Chat commands (`ui/web/commands.js`, explicit phrasings only, so data questions still go to the planner):
  - Find out: `help`, `knowledge`, `what can I see`, `what's protected`, `show approvals` (with Approve and Decline for approvers), `show jobs`, `who has access`, `show my conversations`.
  - Act on the latest answer: `export as csv`, `save as a tool`, `pin this`, `schedule this weekly`, `answer as table` or `answer as text`.
  - Conversation: `summarize`, `download conversation`, `new conversation`.
  - Workspace: `invite x@y as analyst|owner`, `create a token for Claude`, `go to <page>`.
  - Changes (invite, save as a tool) show a confirmation card first. Unknown `/commands` show the help.
- **Knowledge** page and command: the workspace's shared knowledge in one place. It lists tables, approved definitions, verified queries, saved tools, withheld personal columns and operations that need approval, all read through the caller's own access.

## Unreleased: user-friendly Ask and a real-world case

- Answers default to a readable paragraph (`ui/web/narrate.js`: ranking, trend, share and total from the rows, no model call). A **Text / Table** switch in the composer is remembered per browser, and each answer has **Show as table / Show as text**. CSV export, the chart and provenance stay available.
- Conversations sidebar: list, search across every question, rename, pin and delete (`conversation_index` in the chat journal; `/workspace/api/{ws}/conversations`). A pending approval blocks delete.
- **Summarize** (what was found, what needs attention, sources), **Download** as Markdown, and **Copy** on any answer.
- Guidance:
  - The overview shows database-relevant counts (conversations, withheld columns, AI tools) when a workspace has no models or jobs.
  - Empty states say what to do next.
  - The audit trail shows names instead of IDs.
  - Composer labels are in plain words.
  - The checklist counts questions from any device.
- Real-world case: the Chinook music store (`make real-world`, `make real-world-demo`), 14/14 checks against SQL ground truth, shown on the Evaluation page.
- Planner: join guidance, SQL tidying, named refusals for withheld columns and write requests, and an hour's rest for keys that hit a daily quota.

## [Unreleased]

### Added
- Real-key results: Synapse Custom mode built `composed/governed_answer_server.py` on Gemini; `--smart-names` table; one tool vs four with real models (17/20 vs 9/20); golden set with the LLM planner 75/96.
- Chain planner sends compact tool descriptions (≈2.4k instead of ≈21k tokens; free-tier Groq rejected the full ones with 413) plus the argument format once, checks the arguments against the full schema locally, retries once with the error, then uses the deterministic planner.
- Default free-tier models: `gemini-3.5-flash-lite` and Groq `openai/gpt-oss-120b` (`llama-3.3-70b-versatile` was retired).

- Token use: the chain planner answers from deterministic rules first when they are grounded (no model call), caches plans for 10 minutes, checks clarification choices and suggestions with the deterministic planner, trims history to 4 turns, lists tables once for SQL, and asks Groq `gpt-oss` for low reasoning effort. On the golden set the shipped planner made 0 model calls (rules 96/96); with rules off (`SYNAPSEIQ_CHAIN_RULES=0`) the LLM alone scores 74/96.
- **Evaluation** page and `GET /workspace/api/evaluations/summary`: golden set per planner, modes, question types, failures, attacks, approvals, one tool vs many, release receipt.

### Fixed
- Chainlit loads `.env` into every chat process, so keys alone switched `make dev` and `make evaluate` to the LLM planner (golden set 80/96). The chain planner now needs `SYNAPSEIQ_DOTENV=1` (make app) or `SYNAPSEIQ_PLANNER=chain`.
- Gemini reports an invalid key as 400: the chain now rests that key instead of retrying it on every call.
- `composed.answer_pipeline.plan_question` no longer calls `asyncio.run` inside an MCP server's event loop; `is_action` is a function so Custom mode can compose the refusal.
- `eval/one_vs_many.py --scripted`: measures calls and context per tool surface without an LLM key (`eval/results/one_vs_many_scripted.md`).
- Re-recorded narrated walkthrough with the unlock, save-as-tool and activity scenes; new 30-second clip `docs/demo/media/for-synapse.{mp4,gif}` and stills.
- **Free-tier LLM key chain** (`agent/llm_chain.py`): Gemini key 1 → Gemini key 2 → Groq key 1 → Groq key 2, through each provider's OpenAI-compatible endpoint (free-tier models by default). Rate limits, quota, auth and server errors fall through to the next key; limited keys rest for their Retry-After; the planner falls back to the deterministic one when all fail. Used by the planner (`ChainPlanner`), `eval/one_vs_many.py` and Synapse model builds (`automation/synapse_chain.py`; Gemini through Synapse's `custom` provider, Groq through `groq`).
- **Save an answer as a tool**: `POST /v1/workspaces/{ws}/saved-tools` (owners; checked by running it once) adds a route that the next `synapse build --discover` turns into a named tool in the database's server; `GET …/saved/{slug}` runs it under the caller's access.
- **Unlock a table from a question**: `GET /v1/workspaces/{ws}/unlockable` lists tables outside the shared schemas; a question naming one gets an unlock offer instead of an answer from the wrong table. Owners add it in one click (others send a request); its personal-looking columns stay withheld and Synapse rebuilds.
- **Synapse activity** on Data & team: each build and rebuild with tools added and removed, and the saved tools.
- **A Synapse-built MCP server for every connected database** (`backend/workspace_servers.py`). Connecting a database writes a governed API description (one documented route per table) and runs `synapse build --local --auto` on it, giving one named tool per table (`query_invoices`, …) plus SQL and glossary. **Rebuild** (`POST /v1/workspaces/{ws}/synapse-server`) reruns it with `--discover` and records tools added and removed. Data & team shows the tools, build time and a ready-to-paste MCP config; `python -m agent.synapse_stdio --server <file>` serves it. Needs Node.js 20+; `SYNAPSEIQ_SYNAPSE_BUILD=0` turns it off.
- **`my_access`, added live with `synapse build --discover`** (`GET /v1/workspaces/{ws}/access`): the caller's roles, row scope, withheld columns, limits and approval-gated operations. The agent answers "What can I see?" and "Why are some columns hidden?" with it. `automation/discover_demo.sh` records the before and after (`docs/demo/discover-live-update.md`); the connector now has 7 tools.
- **Column access requests** (`/v1/workspaces/{ws}/access-requests`): someone asks the owner to release a column flagged as personal by mistake, with a reason; a different person (an owner) approves or declines. Approval updates the source's PII rules, refreshes the catalog and rebuilds the Synapse server. Emails, phones, addresses, passwords and similar names can never be released. "What's protected" panel on Data & team.
- **Number provenance**: hover or focus any number in an answer to see its measure and filter, row, tool, source tables, the Synapse call, row scope and correlation ID.
- **Voice questions**: a microphone button in Ask uses the browser's speech recognition (no key).
- **Composed tool for Synapse Custom mode** (`composed/answer_pipeline.py`): five small functions and `governed_answer`, read-only (action requests return `action_not_supported`). `automation/build_composed_tool.sh` builds it with Custom mode and `eval/one_vs_many.py` compares one tool with four (needs a model key). Also `automation/smart_names.sh` (`--smart-names` before/after) and `automation/hosted_build.sh` (hosted build; needs a Synapse key).
- `docs/MCP_SETUP.md`: every Synapse server, which 7 of 39 routes the agent gets and why, and what leaves the machine.
- **Judge walkthrough page** (`docs/judge/index.html`, no sign-in) with live runs recorded through the Synapse-generated server (`automation/record_walkthrough.py`).
- **Narrated 2-minute walkthrough and 45-second trailer** (`automation/narrate.py`, macOS `say`; captions stay up as long as their spoken line).
- README "Who it's for": a short clip, screenshot and MP4 for business users, analysts, developers and data owners, recorded by `automation/record_audiences.cjs` on a fresh `make app`.

### Fixed
- Data & team and Integrations reload when opened, and background refreshes keep what someone is typing in a form.
- SQL mode now runs an analyst's own SELECT as written. Before, the local planner replaced it with retail SQL, which was denied on connected databases. The backend guard still enforces PII, scope and read-only.
- Verified queries, evaluations and reports work on databases connected from the browser: service identities (Curator, evaluator, notifier) get their configured roles there, as `make connect` grants them.
- **`make app`: SynapseIQ as a product.** Email sign-up, a shared sample workspace for every account, and persistent state in `.synapseiq/app`.
- **Connect your data from the browser** (`backend/sources.py`; **Data & team** page; `POST/GET/DELETE /v1/sources`). Paste a PostgreSQL URL: SynapseIQ discovers the tables, withholds PII columns, creates a workspace while running and makes you its owner. URLs are Fernet-encrypted at rest (`SYNAPSEIQ_DATA_KEY` or a 0600 key file beside the store) and never returned. Connected databases come back after a restart. Each workspace is served by its own `Warehouse` through a per-workspace adapter `Router`.
- **Invite teammates** (`/v1/workspaces/{ws}/members`): owners invite by email as analyst or owner. Memberships use the same email-derived identity as accounts, so an invite applies whether the person signs up before or after. Personal access tokens can't manage people.
- **Get started checklist** on the overview (connect data, ask a first question, invite a teammate, use from Claude or Cursor), a first-run welcome screen, and the connected database's name shown in the workspace switcher.
- Plain-English time buckets in answer explanations ("groups by month of issued_on").
- `make test-product` (`tests/e2e/test_product_journey.py` + `tests/experience/product_journey.cjs`): the whole journey in Chrome, through to the invited teammate joining.
- New 70-second walkthrough video recorded by `automation/record_product.cjs`; README reorganised by audience with real-world examples.
- **Self-serve sign-up** (`backend/accounts.py`; `make connect … SIGNUP=all|domain.com`; `SYNAPSEIQ_UI_AUTH=local`). People create an account with email and password on the sign-in page and land in the workspace. The first account becomes the owner (reviewer, approver, operator, auditor); later accounts get the configured roles, optionally limited to email domains. Passwords are scrypt-hashed. Sessions are `siq_ses_` bearers, stored as hashes, that expire after 12 hours and are revoked on sign-out. Sign-up and login are rate-limited. Covered by `tests/backend/test_accounts.py` and a web e2e in `tests/e2e/test_connect_database.py`.
- **`make connect URL=postgresql://…`** (`automation/connect.py`): connect any PostgreSQL database in one command. It discovers tables, flags PII columns by name, warns about writable roles, writes the manifest, grants and environment, and starts the stack. `tests/e2e/test_connect_database.py` checks five plain-English answers against direct SQL on a database SynapseIQ has never seen.
- **Schema-driven planning** (`agent/schema_planner.py`): outside the retail demo, the deterministic planner plans from the caller's own tool schemas. It handles totals, counts, averages, minimum and maximum, filters from profiled values, top-N, and daily to yearly trends. Retail phrase rules and their deliberate clarifications are unchanged.
- **"Did you mean" choices**: clarifications carry `choices`, up to four rephrasings, each dry-planned under the caller's access. The web UI asks one in a single click.
- **Personal access tokens** (`POST/GET/DELETE /v1/tokens`; Integrations → "Use SynapseIQ in your AI tools"). Tokens are read-only, expiring (1–90 days) and revocable, and stored as SHA-256 hashes. They carry the owner's current row scope and PII rules, and can't approve, run jobs or mint tokens. The page generates Claude Desktop, Cursor and Claude Code configuration for the Synapse-generated stdio server. `tests/e2e/test_mcp_client.py`, run in acceptance, drives it with a real MCP client.
- [Viability review](docs/review/viability-2026-12-07.md): target users, USP, research (projects, products, papers), remaining gaps and the re-rating.
- **Applied-policy disclosure.** Query and SQL tool results carry `policy` (row scope applied, PII columns withheld, row cap and whether it was reached). The web answer shows it as an "Access applied" row. Covered by a backend test and a browser assertion for the South user.
- **Answer change attribution** for pinned answers (`answerSnapshot` and `answerChange` in `ui/web/ui.js`). A re-run shows per-row value changes and why they happened: definition (release revision or glossary version), query (different SQL), access (different sources) or data (a new source run, or the same definition and query with moved values). Rate changes are shown in percentage points. Covered by `tests/experience/answer_change.test.mjs` and a browser step in `web_smoke.cjs`.

### Changed
- **Web workspace redesign.** The "audit report" look replaces the dark purple theme:
  - light paper pages with an ink navigation rail and one yellow accent; dark mode follows the system setting
  - Manrope, self-hosted so the strict CSP still holds
  - every text size is 12.5px or larger; numeric columns are right-aligned with tabular figures
  - the largest chart bar is highlighted; answers are framed as receipts with a compact action bar
  - the sign-in page shows a real answer receipt; dialogs widen for tables; the sidebar is full height
  - all accessible names are unchanged
- Demo video, GIF, screenshots and slide deck re-recorded on the new UI, with Azure wording removed. README rewritten.
- **PostgreSQL replaces Microsoft Azure Synapse.** Removed: `infra/` (Bicep), `synapse/` (SQL, pipelines, Spark), `functions/`, `ml/`, `tests/azure/`, the Synapse adapter, the ODBC driver, `automation/deploy.sh` and the ACR release workflow. Restore from `5468c84` if ever needed. The `azure` profile now means Entra ID identity only, and requires `SYNAPSEIQ_WAREHOUSE_URL`. Curator publishes views through governed backend events unless an external publisher URL is set. `automation/release.sh` pushes to any OCI registry.
- Shared dependency versions are aligned across services: fastapi 0.165, httpx 0.29, mcp 1.30, azure-identity 1.27, uvicorn 0.54.

### Added
- **PostgreSQL warehouse adapter** (`backend/warehouse.py`, `SYNAPSEIQ_WAREHOUSE_URL`):
  - discovers tables from `information_schema` and profiles text columns
  - runs every statement in a read-only transaction with a timeout
  - expands reviewed and released views per query, so no DDL rights are needed
  - estimates scans from the `EXPLAIN` plan tree
  - stays at parity with the in-memory adapter (`tests/backend/test_warehouse.py`; CI runs Postgres 17)
- `make real-data-dev` loads the real data into a local cluster (`automation/postgres.sh`).
- **Time buckets.** Typed tools accept `time_grain` (day, week, month, quarter or year; weeks start Monday) and output a `<column>_<grain>` column. The planner understands "by month", "monthly", "weekly" and "trend". "Orders by month" counts orders.
- **More Synapse-generated tools.** The 2nd Brain Labs Synapse server now also generates `workspaces`, `glossary`, `list_approvals` and `get_approval`. The agent routes workspace lookup, glossary and approval-status reads through it, and external MCP clients get all six tools. Approval decisions stay off MCP.
- **LLM planner by default when configured.** Setting `SYNAPSEIQ_LLM_MODEL` selects the OpenAI-compatible planner.
- **Real data locally**: `make real-data` builds a catalog from the public UCI Online Retail II transactions, `make real-data-dev` runs the full stack on it without Azure, and `make real-data-check` compares chat answers with independently computed ground truth. It also checks row scope, PII refusal, the approval gate, and Synapse-generated transport (9/9).
- **Synapse server for any MCP client**: `python -m agent.synapse_stdio` serves the unedited Synapse-generated MCP server over stdio, under one caller's token, with backend policy enforced.
- **OpenAI-compatible planner** (`SYNAPSEIQ_PLANNER=openai`): the Azure planner's prompt and checks against Ollama, LM Studio, vLLM or OpenAI.
- **Demo media**: a silent captioned walkthrough video (`docs/demo/media/synapseiq-demo.{mp4,gif}`) recorded from a fresh fixture stack by `automation/record_demo.{cjs,py}`, and a slide deck (`docs/demo/SynapseIQ.pptx`, built by `automation/build_deck.py`). The fixture login now offers the `steward` role.
- **Protected view releases.** These add private rehearsal in a disposable side backend through the Synapse-generated MCP server, graded by an independent integer-cent oracle (`eval/release_oracle.py`, frozen suite R01–R12 in `eval/release/`). Approval is revision-bound and must come from a reviewer other than the stager, enforced by the backend with compare-and-set. Rollback needs a binding. Ask answers carry `release` and `transport_trace`. `make judge-proof` produces a portable receipt that `python -m eval.check_receipt` verifies offline. A new fixture user, `steward`, completes the two-identity control.
- **Scheduled reports with threshold alerts**: schedule an answered read hourly, daily or weekly, with an optional alert. The Curator scheduler (`CURATOR_REPORT_SECONDS`, default 60) asks the backend to run due reports. The backend runs each as its owner with the owner's current access, and a revoked grant suspends the report.
- **Plan-based pre-execution scan check**: fixture `EXPLAIN QUERY PLAN` with real row counts. A `max_scan_rows` ceiling returns `scan_too_large` with a fix hint, and the estimate appears in each answer's details.
- **Answers cite reviewed definition versions** (`definitions_used`).
- **Plain-English SQL explanations** (`sql_explanation` on ask responses, from `agent/sql_explain.py`). They are deterministic sqlglot descriptions of the exact statements executed and appear above the SQL in the web UI.
- **Pinned answers**: pin a question and re-run it from the Overview. Each re-run is a fresh governed query under the viewer's identity.
- **2nd Brain Labs Synapse integration**: the agent's tool discovery and execution run through an MCP server the Synapse CLI generates from the backend's FastAPI routes (`agent/synapse_auto_server.py`). It is hosted by `agent/synapse_connector.py` with per-caller identity. CI verifies the file is reproducible from the CLI.
- **CSV export** of tabular answers in the web Ask view, with RFC 4180 quoting and a guard against CSV formula injection.
- **Follow-up question chips** ("Ask next") after the latest answer, drawn from planner-checked recommendations.
- **Recommended starter questions** per caller: dry-planned, access-filtered, cached for 10 minutes (`/v1/chat/{ws}/recommendations`).
- **Column value profiles**: low-cardinality, non-PII values in the catalog and tool metadata; withheld from row-scoped callers.
- **SQL guard hints** (`did_you_mean`, readable columns only), with one planner self-correction pass.
- **Verified queries** (golden SQL memory): save an answer as an `example` proposal, approved by a reviewer and dry-run by the evaluator, then reused by the planner.
- **Background approvals** with progress polling, and **targeted evaluations** scoped to the cases a proposal affects.
- Apple `container` launcher (`make container-up`, `PORT_BASE`).
- MIT license, contributing guide, security policy, code of conduct, configuration reference, `.env.example`, PR and issue templates.


### Fixed
- **Top-N answers show the ranking value.** "Top 10 orders by order amount" now returns the amount. Answers that name their fields are unchanged.
- **Scan guard regression.** Indexed join keys made SQLite report a cubic self-join on `<` as cheap index searches. Range searches inside joins now multiply in both estimators, and a test covers the case.
- **Real-data tools shadowed a standard-library module.** Run as scripts, `automation/queue.py` hid the standard library `queue`. They now run as modules (`python -m automation.real_data`).
- `COUNT(*)` in read-only SQL was always refused as `pii_policy`: sqlglot 28 keeps None-valued slots on `Star`. Regression test added.
- A duplicate `schedule` UI action handler silently disabled the Curator digest **Run now** button (caught by the browser smoke test).
- The PII scrubber corrupted about 1% of UUIDs in automation notices, which caused digest 422s.
- Curator publication lock stuck after an interrupted approval: approvals now resume, and stale locks can be taken over after a TTL.
- Re-staging a pack duplicated open proposals.
- Negative `latency_ms` after a wall-clock step.
- CI chat startup crash from opentelemetry 1.46 (pinned to 1.45.2).

## [0.1.0] - 2026-12-03

- Initial fixture stack: MCP backend, LangGraph agent, Chainlit and web UI, Curator with evaluation and rollback, Azure infrastructure templates.
