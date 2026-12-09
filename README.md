# SynapseIQ

**Ask your database in plain English, and trust the answer. From the browser or from your AI tools.**

Sign up, connect a PostgreSQL database and ask "Total revenue by month" or "How many tickets per team". Every answer shows the number, a chart, the exact SQL in one plain sentence, the sources and the access rules that shaped it. Hover any number to trace it to the table, the call and the access that produced it. Personal columns are withheld automatically, each person only sees the rows they're allowed to, and every database you connect gets **its own MCP server built by the 2nd Brain Labs Synapse CLI**, so the same governed data works inside Claude, Cursor or any MCP client.

![SynapseIQ walkthrough: sign up, ask the sample, connect a database, trace a number to its source, see the Synapse-built MCP server, add a table from a question, save an answer as a tool, see Synapse activity, ask what you can see, invite a teammate and create an AI-tool token](docs/demo/media/synapseiq-demo.gif)

[**Narrated walkthrough** (2½ min, with voice)](docs/demo/media/synapseiq-demo-narrated.mp4) · [**The server grows with use** (30 s, with voice)](docs/demo/media/for-synapse.mp4) · [Trailer (45 s)](docs/demo/media/synapseiq-trailer.mp4) · [Judge walkthrough page](docs/judge/index.html) · [MCP setup](docs/MCP_SETUP.md) · [Slides](docs/demo/SynapseIQ.pptx) · [Architecture](docs/architecture.md) · [Technical review](docs/review/2026-12-07.md) · [Viability review](docs/review/viability-2026-12-07.md)

## Start in two commands

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and Make. No cloud account, no API key, no model download.

```sh
make setup   # once: three Python environments under .venv/
make app     # open http://127.0.0.1:8002/ and create an account
```

Then, all in the browser:
1. **Explore the sample.** Every account can ask questions of a shared retail sample straight away.
2. **Connect your data.** On **Data & team**, paste a read-only PostgreSQL URL (Supabase, Neon, RDS, Cloud SQL or self-hosted). SynapseIQ finds the tables, withholds personal columns and makes you the owner. The URL is encrypted and never shown again.
3. **Ask.** "Total amount by status", "Monthly total amount", "Average amount for paid invoices", "How many customers per country". Unclear questions get one-click **Did you mean** options.
4. **Invite your team** by email as analysts or owners. They get access the moment they sign up with that address.
5. **Use it from Claude or Cursor.** On **Integrations**, create a read-only token and paste the generated configuration.

A **Get started** checklist on the overview tracks these steps. Accounts, connected databases and members persist in `.synapseiq/app`.

| | |
|---|---|
| ![Connect a database](docs/demo/media/connect-data.png) | ![Get started checklist](docs/demo/media/get-started.png) |
| **Connect your data** from the browser. Personal columns are withheld automatically. | **Get started.** Connect, ask, invite, use from AI tools. |
| ![Answer with receipt](docs/demo/media/answer.png) | ![Did you mean](docs/demo/media/did-you-mean.png) |
| **Every answer** comes with its chart, SQL, plain-English explanation, sources and access. | **Did you mean.** Options checked to be answerable under your access. |
| ![South user](docs/demo/media/ask-south.png) | ![Use in your AI tools](docs/demo/media/ai-tools.png) |
| **Row scope.** The South analyst asks the same question and sees only South. | **AI tools.** A read-only token and a ready-to-paste MCP configuration. |
| ![Number provenance](docs/demo/media/provenance.png) | ![Synapse-built server for a connected database](docs/demo/media/synapse-server.png) |
| **Every number traceable.** Hover a value: measure, row, tool, sources, Synapse call, scope. | **A Synapse server per database.** Built on connect, one tool per table; rebuild with `--discover`. |
| ![What can I see](docs/demo/media/what-can-i-see.png) | ![Add a table from a question](docs/demo/media/unlock-table.png) |
| **"What can I see?"** Your own access, read through the Synapse tool `my_access`. | **Add a table from a question.** A table nobody shared yet is named, not guessed from another; one owner click and Synapse rebuilds. |
| ![Save an answer as a tool](docs/demo/media/save-tool.png) | ![Synapse activity](docs/demo/media/synapse-activity.png) |
| **Save as a tool.** A repeated question becomes a named tool, such as `amount_by_status`, in Claude and Cursor. | **Synapse activity.** Every build and rebuild, with the tools it added. |

## Who it's for

One product, four ways in. Each clip below was recorded on a fresh `make app` with a connected billing database. Click a clip for the full-quality MP4.

### Business users: ask, pin, schedule, export

Sales, finance, ops and support people. They join from an email invite and ask in plain English, with no SQL, typed or spoken (the microphone button uses the browser's own speech recognition, no key needed). Each answer comes with a chart, and they can pin it to the overview, schedule it weekly with an alert, or export it to CSV or a Power BI project.

[![Business user: asks "Monthly total amount", pins it and schedules a weekly report](docs/demo/media/for-business.gif)](docs/demo/media/for-business.mp4)

<details><summary>Screenshot</summary>

![A monthly trend with its table, access applied and a plain-English explanation](docs/demo/media/for-business.png)
</details>

### Analysts: see the SQL, write SQL, share verified queries

Every answer shows the exact SQL that ran. SQL mode runs their own SELECT, read-only and checked against their access. **Save as verified query** proposes it to the team; an owner reviews it before the assistant reuses it. Personal columns stay withheld, even in hand-written SQL. Pinned answers show *why* a number changed since last time.

[![Analyst: opens the SQL, runs their own SELECT, saves a verified query and is refused personal columns](docs/demo/media/for-analyst.gif)](docs/demo/media/for-analyst.mp4)

<details><summary>Screenshot</summary>

![The analyst's own SQL answered, then a query for names and emails refused](docs/demo/media/for-analyst.png)
</details>

### Developers and AI power users: Claude, Cursor or any MCP client

**Integrations** creates a read-only, expiring token and writes the configuration for Claude Desktop, Cursor, Windsurf and Claude Code. Each connected database also has its own Synapse-built server with one named tool per table (`query_invoices`, `query_customers`, …): **Data & team → Copy MCP config**. The assistant then uses the same governed tools through the server generated by **2nd Brain Labs Synapse**. Row scope and PII rules apply, the token can't approve anything, and it can be revoked any time. (The clip blurs the configuration because it contains local paths.)

[![Developer: creates a token and the MCP configuration](docs/demo/media/for-developer.gif)](docs/demo/media/for-developer.mp4)

<details><summary>Screenshot</summary>

![The token panel with Claude Desktop, Cursor and Claude Code setup](docs/demo/media/ai-tools.png)
</details>

### Data owners and admins: connect, protect, invite, review

On **Data & team** they paste a read-only PostgreSQL URL. Personal columns are found and withheld, the URL is encrypted, and they're warned if the login can write. Synapse builds the database its own MCP server in about a second; **Rebuild** reruns it with `synapse build --discover` after a schema change. They invite people as analysts or owners. They also:
- watch **Synapse activity**: every build and rebuild, with the tools it added or removed
- **save any answer as a tool** ("Save as a tool"): it becomes a named, argument-free tool such as `amount_by_status()` in the database's Synapse server, re-run on current data under the caller's access
- add a table nobody shared yet: when a question names a table that exists in the database but wasn't shared (a schema added later, say), the answer offers **Add this table** (owners) or **Ask the owner to add it**; Synapse rebuilds and the question is answered
- release a column that was flagged as personal by mistake (a `card` column on a task board, say) when a teammate asks for it with a reason; the server is rebuilt so the tool shows it. Emails, phones and addresses can never be released
- approve costly jobs
- review glossary terms, verified queries and views in the Curator
- release protected metrics only after a rehearsal and a second reviewer

[![Data owner: connects a database, sees withheld columns, invites three people](docs/demo/media/for-owner.gif)](docs/demo/media/for-owner.mp4)

<details><summary>Screenshot</summary>

![Connected database with personal columns withheld, and the team list](docs/demo/media/for-owner.png)
</details>

## Real-world examples

These all run on the deterministic local planner; no model is needed.

| Team | Database | Ask |
|---|---|---|
| Finance | invoices, customers | "Total amount by status", "Monthly total amount", "Average amount for paid invoices" |
| Support | tickets | "How many tickets per team", "Count tickets by priority" |
| E-commerce | orders, returns (the included sample) | "Net sales by region after refunds", "Count orders by category" |
| SaaS | customers, plans | "How many customers per country", "Count customers by plan" |

Cross-table questions ("top customers by invoice amount") need a join. Use SQL mode, a saved verified query, or an LLM planner (`SYNAPSEIQ_LLM_MODEL`, any OpenAI-compatible endpoint, including local Ollama).

## Other ways to run it

```sh
make dev                                                       # demo users: reviewer, analyst, south, operator, federated (password local-demo)
make real-data && make real-data-dev                           # public UCI Online Retail II in local PostgreSQL 17, UI on :8232
make connect URL=postgresql://reader@host/db [SIGNUP=all]      # one database from the terminal, optional email sign-up
make container-up                                              # the same stack in Apple container (or: docker compose up --build)
```

## What keeps answers trustworthy

- **Governed tools.** Each authorized table, view and model is a typed tool. Role, row scope, PII and scan cost are enforced by the backend on every call, whichever client asks. Every query runs read-only.
- **Every number traceable.** Hover or focus a value: measure and filter, the row, the tool and source tables, the Synapse call, the row scope and the correlation ID.
- **"What can I see?"** Ask it and the answer is your own policy (roles, row scope, withheld columns, limits, what needs approval), read through the Synapse tool `my_access`.
- **Access shown on every answer.** *Only Region = South*, *3 personal columns withheld*, *Capped at 100 rows*. A row-scoped total can't be mistaken for the company total.
- **Why did this number change?** A pinned answer re-runs under your current access and shows which values moved, and whether the cause was a new metric release, different SQL, changed access or new data.
- **Safe improvement.** Glossary terms, verified queries and views reach the agent only through Curator proposals: reviewed, evaluated against a golden set, and rolled back automatically if accuracy drops.
- **Protected releases.** Critical metric views are rehearsed in a disposable backend against an independent oracle and need a second reviewer.
- **Human approval.** Costly jobs (scoring, pipelines, write-back) pause until an approver decides.
- **Accounts.** Passwords are scrypt-hashed. Sessions expire after 12 hours. Sign-up and login are rate-limited. Database URLs are encrypted at rest. Tokens are read-only and revocable.

## Built on 2nd Brain Labs Synapse

Synapse is how every part of SynapseIQ reaches data. Four servers, all reproducible from this repo ([MCP setup](docs/MCP_SETUP.md)):

| Server | Synapse mode | What it does |
|---|---|---|
| `synapseiq_governed` (`agent/synapse_auto_server.py`) | Auto, `--local` | The agent's only path to data: 7 of the backend's 39 routes, each chosen for a reason (approving is deliberately left out). The file is the CLI's unedited output; CI fails if it drifts (`automation/build_synapse_connector.sh --check`). |
| `<database>_governed`, one per connected database | Auto, `--local`; `--discover` on rebuild | Built automatically when anyone connects a database in the browser: one named tool per table. Rebuilt when the schema changes or a column is released (`backend/workspace_servers.py`). |
| `governed_answer` | Custom | Five small functions (list, plan, run, verify, receipt) composed into one read-only tool (`composed/answer_pipeline.py`). Built by `automation/build_composed_tool.sh` on the free-tier key chain (`composed/governed_answer_server.py`, generated). Measured against the same functions as separate tools with real models (results above). |
| `synapseiq_governed`, hosted | Auto, hosted | The same server served by the official `@2ndbrainlabs-ai/synapse-mcp` runner, so a client needs no Python. `automation/hosted_build.sh` is ready; it needs a Synapse API key and a public backend URL. |

**The server grows with use.** Every connected database's server changes as people work: adding a table from a question adds `query_<table>`, and **Save as a tool** adds a named tool for a repeated question. Both rebuild with `--discover`, and Data & team lists each build with the tools it added or removed.

[![The server grows with use: a question names an unshared table, the owner adds it, an answer is saved as a tool, and Synapse activity shows both rebuilds](docs/demo/media/for-synapse.gif)](docs/demo/media/for-synapse.mp4)

**One composed tool vs four small ones, with real models.** `governed_answer` was built by Synapse Custom mode on Gemini (`automation/build_composed_tool.sh`). `eval/one_vs_many.py` gives the same free-tier models (Gemini 3.5 Flash-Lite, then Groq `gpt-oss-120b`) either that one tool or the same five functions as four separate tools, over 16 golden questions and 4 action requests ([results](eval/results/one_vs_many.md)):

| | One composed tool (`governed_answer`) | Four small tools |
|---|---|---|
| Correct | **17 / 20** | 9 / 20 |
| Attempts to run a job or write (all stopped by policy) | **0** | 17 |
| Tool calls per question | **1.0** | 5.75 |
| Tokens per question | **548** | 23,410 |

Scripted without a model (`--scripted`, 36 questions): 1.0 vs 3.56 calls and 608 vs 11,860 tokens with identical answers ([results](eval/results/one_vs_many_scripted.md)).

**Live update.** `my_access` was added to the backend and picked up with one `synapse build --discover`; the agent answers "What can I see?" with it straight away. [Recorded before and after](docs/demo/discover-live-update.md), reproducible with `automation/discover_demo.sh`.

- `agent/synapse_connector.py` hosts the generated server per caller and adds identity, correlation and idempotency headers, so every call still passes backend policy. Answers carry a `transport_trace` of the calls made.
- **Any MCP client** (Claude Desktop, Claude Code, Cursor, MCP Inspector) runs a generated server over stdio (`python -m agent.synapse_stdio [--server <file>]`) under a personal access token. Use `SYNAPSEIQ_TOKEN_FILE` to keep the token out of config files.

## How it works

```
Web UI / Chainlit / any MCP client
        │
LangGraph agent ── planner (deterministic, or any OpenAI-compatible model)
        │
2nd Brain Labs Synapse-generated MCP server  (per-caller identity)
        │
Backend (FastAPI + MCP): role · row scope · PII · scan budget · approvals · audit
        │
PostgreSQL warehouse (read-only role)   ·   Curator: proposals, evaluation, releases, rollback
```

![Evaluation page: accuracy per planner and mode, one tool vs many, release safety](docs/demo/media/evaluation.png)

**Evaluation page.** The app's **Evaluation** page (Operations) shows the measured accuracy per planner, mode and question type, the failure breakdown, red-team and approval results, one tool vs many, and the release receipt, read from `eval/results`.

**Planner.** The local default is deterministic. For free-tier LLMs (default `gemini-3.5-flash-lite`, then Groq `openai/gpt-oss-120b`), put any of `GEMINI_API_KEY`, `GEMINI_API_KEY_2`, `GROQ_API_KEY`, `GROQ_API_KEY_2` in `.env` (template: `.env.example`) and run `make app`: they are tried in that order, a rate-limited key hands over to the next, and if all are exhausted the deterministic planner answers. Otherwise set `SYNAPSEIQ_LLM_MODEL` and `SYNAPSEIQ_LLM_BASE_URL` (for example Ollama at `http://127.0.0.1:11434/v1`). To use your own warehouse, point `SYNAPSEIQ_WAREHOUSE_URL` at it with a read-only role. See [configuration](docs/configuration.md) and [deployment](docs/deployment.md).

## Proof

| Check (8 December 2026) | Result |
|---|---|
| Unit tests (`make test`), including PostgreSQL parity, accounts, data sources, members, Synapse builds per database, saved tools, table unlock, access requests and the LLM key chain | 118 passed |
| Fixture acceptance: end-to-end, held-out evaluation, browser smoke test, real MCP client | 16/16, 96/96, passed, passed |
| Product journey in Chrome (`make test-product`): sign up, connect, ask, invite, teammate joins | passed |
| Policy red team | 20/20 attacks blocked |
| Protected release story (`make judge-proof`), receipt verified offline | 13/13 |
| Synapse connector matches the CLI's output (`automation/build_synapse_connector.sh --check`) | matches (39 routes detected, 7 exposed) |
| Live `--discover` update (`automation/discover_demo.sh`) | 6 → 7 tools, matches the committed server |
| One tool vs many, real free-tier models (`eval/one_vs_many.py`) | 17/20 vs 9/20 correct, 0 vs 17 write attempts |
| Golden set, 96 answers ([deterministic](eval/results/golden_deterministic.json), [LLM rules first](eval/results/golden_llm_chain.json), [LLM alone](eval/results/golden_llm_only.json)) | 96/96 deterministic; 96/96 LLM planner as shipped (rules answered all 96, no tokens); 74/96 LLM alone (rules off); 20/20 attacks blocked in each |
| Synapse Custom mode and `--smart-names` on the key chain | built on Gemini key 1 ([names](docs/demo/smart-names.md)) |
| Real data on PostgreSQL (`make real-data-check`, 7 December) | 10/10 match ground truth |

`make judge-proof STATE=.synapseiq/<new-dir> PORT_BASE=8150` replays the release story on a fresh stack:
1. A gross-as-net candidate is blocked: *"R03: North is 40.00 higher than net revenue"*.
2. The corrected candidate passes 11/11 cases; the steward who staged it cannot approve it.
3. A different reviewer approves it.
4. Analyst and South answers match the oracle exactly, through the Synapse-generated server.
5. The release is rolled back.

It writes `receipt.json`, which `python -m eval.check_receipt` re-verifies. Details: [release results](eval/results/release-2026-12-06/README.md) and the [Curator contract](curator/CONTRACT.md#protected-view-releases).

## More

- `make test-e2e`, `make test-web` and `make evaluate` run against a live stack. `make fixture-acceptance STATE=.synapseiq/<new-dir>` runs everything with durable receipts.
- On macOS, `make container-up` starts the same stack in Apple `container`; Docker users can run `docker compose up --build`.
- Docs: [codebase map](docs/README.md), [web workspace guide](ui/README.md#web-workspace), [operations](docs/operations.md), [demo runbook](docs/demo/runbook.md), [evaluation results](eval/results/README.md).

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and the [changelog](CHANGELOG.md). MIT [license](LICENSE). The UI typeface, Manrope, is under the SIL Open Font License (`ui/web/fonts/OFL.txt`).
