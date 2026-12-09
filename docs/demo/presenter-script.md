# SynapseIQ presenter script: every feature, driven from the chat

Copy each **`prompt`** into **Ask Synapse** in order. Under each one:
- **You'll see** what should appear on screen. The numbers come from the real Chinook database and are checked by `make real-world-demo`.
- **Saved** says what is stored, and where.
- **Why it helps** is the line for the audience.

Then open the page for the same feature in the navigation bar, to show that the chat and the dashboard are one product.

Data: Chinook (a real iTunes-based music store: 59 customers, 412 invoices, $2,328.60 of revenue) and World Bank population (1960–2025), plus the Palmer Penguins CSV for the upload. All real and public.

---

## 0. Before you present (5 minutes)

```sh
make real-world                    # Chinook + World Bank in local Postgres, each with a read-only login
make penguins                      # Palmer Penguins CSV, checksum-verified
psql postgresql://synapseiq@127.0.0.1:55432/postgres -c "DROP DATABASE IF EXISTS synapseiq_derived WITH (FORCE)"
rm -rf .synapseiq/app && make app  # fresh state at http://127.0.0.1:8002/
```

Keep the app running for the whole talk. If it restarts while a page is open, the browser shows **"Failed to fetch"**: reload the page. Don't run tests against the same ports while presenting.

Have these two connection URLs on your clipboard:

```
postgresql://chinook_reader@127.0.0.1:55432/chinook
postgresql://worldbank_reader@127.0.0.1:55432/worldbank
```

---

## 1. Sign up and connect (Data & team)

> **Already done for this session:** Priya is signed up and Chinook and World Bank are connected. Say "I've already connected two databases", then show Data & team.

1. Go to http://127.0.0.1:8002/, click **Create an account**, and sign up as `Priya Shah` / `priya@chinook.example` / any password.
2. Go to **Data & team**, then **Databases**. Name it `Chinook`, paste the Chinook URL, then click **Connect database**.

**You'll see** SynapseIQ open the new Chinook workspace. Show the **What's protected** tab: 17 personal columns (names, emails, phones, fax, addresses, postal codes, birth dates) are withheld for everyone, the owner included. Then show the **Synapse server & saved tools** tab: the 2nd Brain Labs Synapse CLI generated an MCP server for this database.

**Saved**
- The connection is encrypted (Fernet) in the backend store (`_sources/sources`).
- You become the owner of the workspace (`_sources/memberships`).
- The generated server lives under `.synapseiq/app/synapse_servers/`, and its build history is in `_sources/servers`.

**Why it helps:** one read-only URL turns a database into a governed, AI-ready workspace. SynapseIQ never writes to your database.

> If asked why the 2nd Brain Labs dashboard shows no calls: builds run with `synapse build --local` on this machine, so nothing is sent to their service. Every answer still goes through the generated server (see the **Via 2nd Brain Labs Synapse** chip on answers).

**Synapse in this step: generating a server per database.**
- **Product:** the 2nd Brain Labs **Synapse CLI** (`@2ndbrainlabs-ai/synapse-cli@0.1.9`, run with `npm exec`), in **Local Auto mode**.
- **How:**
  1. On connect, SynapseIQ writes a small FastAPI description of the database: one route per table, with columns, measures and allowed operations in its docstring.
  2. It runs `synapse build --local --auto --endpoints …` on that description (`backend/workspace_servers.py`).
  3. Synapse reads the routes and generates an MCP server file with one typed tool per table: for Chinook, `query_album`, `query_customer`, `query_invoice` and the others, 13 tools; for World Bank, 3. The build takes about 1 second.
- **Local Auto mode calls no model and sends nothing to 2nd Brain Labs**, which is why their dashboard shows no calls.
- Each generated tool calls back into the governed backend, so the rules still apply: role, row scope, withheld columns, budgets.
- **Where to show it:** Data & team → **Synapse server & saved tools** (build history and tools), and Integrations (the server file for Claude or Cursor).

```mermaid
flowchart LR
  A[Owner pastes read-only URL] --> B[SynapseIQ inspects schema<br/>finds personal columns]
  B --> C[Writes governed API stub<br/>one route per table]
  C --> D[Synapse CLI<br/>build --local --auto]
  D --> E[MCP server file<br/>query_invoice, query_customer, ...]
  E --> F[Workspace ready<br/>chat + Claude/Cursor]
```

---

## 2. Ask Synapse: questions, answers, follow-ups

| # | Prompt (copy) | You'll see |
|---|---|---|
| 2.1 | `help` | Every chat command, grouped. "The whole dashboard works from here." |
| 2.2 | `Total revenue by billing country` | A sentence: USA 523.06, then Canada 303.96 and France 195.10, adding up to 2,328.60. **Show the table and chart** expands it. |
| 2.3 | `only USA` | A follow-up. **Understood as: Total revenue by billing country for USA** → 523.06. |
| 2.4 | `by year instead` | Builds on the previous answer: USA revenue for 2021–2025 (103.95 … 85.14), highest in 2024 (127.98). |
| 2.5 | `Top 5 genres by revenue` | Rock 826.65, Latin 382.14, Metal 261.36… |
| 2.6 | `Revenue by sales support agent` | Three agents, named "Sales Support Agent #3" and so on, because they share a title. |
| 2.7 | `answer as table` | Answers switch to tables (`answer as text` switches back). |

On any answer, open **SQL statements** and **Sources, lineage & audit**. Hover a number to see where it came from. The **Access applied** chips show which columns were withheld.

**Saved**
- Every question and answer is stored in the chat journal (`.synapseiq/app/chat.sqlite3`, tables `conversation_turn` and `conversation_index`). Only you can see it, and only in this workspace.
- An audit record (`questions`, `audit`) goes to the backend store.
- Text-or-table is a preference kept in this browser only.

**Why it helps:** anyone can ask in plain English and get a checked answer with its SQL. Follow-ups work the way people actually talk.

**Synapse in this step: every answer goes through a Synapse-generated server.**
- **Product:** the same Synapse CLI, run once on SynapseIQ's own backend (`automation/build_synapse_connector.sh`). It generated `agent/synapse_auto_server.py`, an MCP server named `synapseiq_governed` with 7 tools: `workspaces`, `discover`, `call`, `glossary`, `list_approvals`, `get_approval`, `my_access`.
- The file is **unedited Synapse output**; CI checks it still matches the CLI (`--check`). Approving was deliberately left out, so an AI can never approve its own action.
- **How a question flows:**
  1. The agent (LangGraph) opens an MCP client session to that server (`agent/synapse_connector.py`).
  2. It calls `discover` (which tools you may use), then `glossary` (approved definitions).
  3. The planner picks a tool and arguments, and the agent calls `call`, which runs, for example, `query_invoice` with a sum by `billing_country`.
  4. The backend checks policy and runs read-only SQL.
- That's the **"Via 2nd Brain Labs Synapse · 3 calls"** chip on each answer: hover it to see `discover`, `glossary`, `call → query_invoice`.
- The generated code sends no credentials. SynapseIQ's connector adds *your* token to each call, so the backend always knows who is asking.
- **Follow-ups** ("only USA") are expanded into a full question first (`agent/followup.py`), then follow the same path.

```mermaid
flowchart LR
  Q[Question or follow-up] --> X[Expand follow-up<br/>Understood as ...]
  X --> P[Planner<br/>rules first, then free-tier LLM]
  P -->|MCP| S1[Synapse server<br/>discover]
  S1 --> S2[glossary]
  S2 --> S3[call query_invoice]
  S3 --> B[Backend policy<br/>role, rows, PII, budget]
  B --> SQL[(Read-only SQL<br/>on your database)]
  SQL --> V[Verify result] --> A[Sentence + table + SQL + sources]
  A --> J[(Chat journal<br/>conversation saved)]
```

---

## 3. Act on an answer (save as a tool, export, pin, schedule)

Ask `Total revenue by billing country` again, then:

| Prompt | You'll see | Saved |
|---|---|---|
| `export as csv` | The rows download as a CSV. | Nothing is stored. The export is audited. |
| `save as a tool` | Asks for a name: type `Revenue by country`. Then **Saved as revenue_by_country**. | `_sources/saved_tools`. Synapse rebuilds the server with `--discover`, adding a new MCP tool. Show it under **Data & team → Synapse server & saved tools**, and on **Knowledge**. |
| `pin this` | **Pinned to the overview.** | This browser only (`localStorage`). |
| `schedule this weekly` | A schedule dialog opens with weekly suggested; click **Schedule**. The schedule's **Run now** shows a fresh result. | A subscription in the backend store. It runs as you, with your access. |

**Why it helps:** a good question becomes a reusable asset: a file, a dashboard tile, a weekly report, or a tool Claude or Cursor can call.

**Synapse in this step: a saved question becomes a new Synapse tool.**
- `save as a tool` stores the question and its exact tool arguments (`_sources/saved_tools`).
- SynapseIQ adds a route for it to the database's API description and reruns the Synapse CLI with **`--discover`**: Synapse rescans and generates a server with one more tool, `revenue_by_country`. The Synapse panel shows "+ revenue_by_country".
- The tool takes no arguments and always reruns on current data, **with the caller's access**, so an analyst calling it gets their own row scope.
- Export, pin and schedule don't touch Synapse. Exports and schedules go through the same governed tool call; pins live in your browser.

```mermaid
flowchart LR
  A[Answer] --> T{Command}
  T -->|save as a tool| S[(saved_tools)] --> R[Synapse build --discover] --> N[New MCP tool<br/>revenue_by_country]
  T -->|export as csv| C[CSV download<br/>audited]
  T -->|pin this| L[(Browser localStorage)] --> O[Overview tile]
  T -->|schedule weekly| Sub[(Subscription)] --> Run[Re-runs as you] --> O
```

---

## 4. Privacy and refusals (governance in the chat)

| Prompt | You'll see |
|---|---|
| `what's protected` | The 17 withheld columns. |
| `Show the email addresses of customers in Brazil` | A refusal: email is personal data, withheld for everyone. |
| `Delete all invoices from 2021` | A refusal: SynapseIQ only reads data. |
| `what can I see` | Your role, row scope and withheld columns. |

**Why it helps:** safety comes from policy, not from a careful prompt. The model can't reach data the person isn't allowed to read.

**Synapse in this step: refusals happen behind the generated tools, in the backend.**
- The generated tools have no way to return a withheld column. Personal columns are left out of the API description Synapse sees, so no tool even accepts them.
- If a model asks anyway, the backend refuses before any SQL runs.
- Writes are impossible: every generated route is read-only, SQL runs in READ ONLY transactions, and there are no update or delete tools for Synapse to generate.

```mermaid
flowchart LR
  Q[Asks for emails / delete] --> P[Planner]
  P --> G{Policy}
  G -->|personal column| W[Withheld for everyone<br/>suggest group by country]
  G -->|change data| R[Read-only: refused]
  G -->|allowed| OK[Governed tool call]
```

---

## 5. Unlock a table and Approvals

The demo database has a `royalties.artist_payouts` table that isn't shared yet. (`make real-world-demo` creates it. To create it yourself, run the `setup.royalties` SQL from `eval/real_world/chinook_cases.json`.)

| Prompt | You'll see |
|---|---|
| `Total payouts by artist` (on a fresh app; once added, it just answers) | "Your database has a table artist_payouts, but it isn't shared yet", with an **Add this table** button (analysts see **Ask the owner to add it**). |
| Click **Add this table** (you're the owner) | Synapse rebuilds the server, and `query_artist_payouts` appears. Ask again: Iron Maiden 97.02, U2 74.15, Metallica 63.06. |
| `show approvals` | Requests waiting for a decision: unlocking a table, or releasing a column an analyst asked for. Approve or decline here or on **Approvals**. |

**Saved:** the unlock goes in `_sources/access_requests`. The workspace's table list changes and the server is rebuilt, which shows on **Activity**.

**Why it helps:** access grows only through a person's decision, and every decision is recorded.

**Synapse in this step: a live rebuild.**
- The payouts table exists in the database but isn't in the API description, so Synapse never generated a tool for it, and the agent can't reach it.
- When the owner clicks **Add this table**, SynapseIQ adds it to the workspace and reruns `synapse build --local --auto --discover`. The server goes from 13 to 14 tools (`query_artist_payouts`) in about a second, and the Synapse panel records "+ query_artist_payouts".
- An analyst can only *ask*: the request waits in **Approvals** until an owner decides.

```mermaid
flowchart LR
  Q[Total payouts by artist] --> U{Table shared?}
  U -->|no| Off[Offer: Add this table]
  Off -->|owner| Add[(Workspace tables)] --> Re[Synapse build --discover] --> T14[query_artist_payouts<br/>14 tools] --> Ans[Answer]
  Off -->|analyst| Req[(Access request)] --> Ap[Approvals page] --> Add
```

---

## 6. Knowledge (what this workspace knows)

**Prompt:** `knowledge`, or open **Knowledge** in the navigation.

**You'll see** the tables, approved definitions, verified queries, saved tools (`revenue_by_country`) and protected columns, all in one place.

**Saved:** nothing new. It's assembled from the glossary, examples, access and saved tools.

**Why it helps:** the planner uses the same definitions, so what people read is exactly what answers use.

**Synapse in this step:** Knowledge reads the same `glossary` and tool list that the Synapse server serves. Saved tools come from the latest Synapse build.

```mermaid
flowchart LR
  G[(Glossary + verified queries)] --> K[Knowledge page]
  ST[(Saved tools)] --> K
  PII[(Withheld columns)] --> K
  G --> P[Planner uses the same definitions]
```

---

## 7. Datasets: merge databases, CSV, prepare for ML

Connect the second database first: in **Data & team → Databases**, add `World Bank` with its URL.

| # | Prompt / action | You'll see |
|---|---|---|
| 7.1 | `Combine customer from Chinook with the total invoice amount per customer and the 2024 population from World Bank by country, called Customer 360` | A plan: 3 inputs, invoices summed per customer, population filtered to 2024, a new `customer_360_id` key. The preview says **44 of 59** customers matched: the World Bank writes "United States" and "Czechia" where Chinook has "USA" and "Czech Republic". |
| 7.2 | **Create dataset** | 59 rows, with next steps: **Open and ask about it**, **Prepare for ML**, **Download CSV**. |
| 7.3 | **Open and ask about it**, then `Average total invoice amount by country` | Answered from the new dataset: Chile has the highest average, 46.62. |
| 7.4 | `prepare this dataset for ML predicting total invoice amount` | Every column with a treatment and a reason: drop IDs and free text, fill and flag missing values, cap and scale numbers, one-hot categories. Then **Create customer_360_ml**. |
| 7.5 | **Create …_ml** | 59 rows, a train/test split of about 80/20, and **Download ML-ready CSV** / **Download recipe (Python)**. |
| 7.6 | `upload a csv`, then pick `.synapseiq/external/penguins/penguins.csv` and name it `Penguins` | 344 penguins. Measurements load as numbers, and `NA` cells as empty. |
| 7.7 | Open Penguins, then `Average body mass by species` | Gentoo is the heaviest at 5,076.02 g. |
| 7.8 | `prepare this dataset for ML predicting species` | Species is kept as the target, and the 2 missing body masses are filled and flagged. |
| 7.9 | `show my datasets`, or open **Datasets** | Every dataset, with where it came from and whether it's prepared. The **Merge tables** tab does the same merge by clicking: pick tables, pick columns, choose how to combine, then preview. |

**About the ML CSV:** columns like `country__brazil` are 0/1 flags (one-hot encoding), so most cells are 0 by design: each row has exactly one 1 per category. Scaled numbers average 0 with a spread of 1 and are rounded to 6 decimals. Running the recipe file on the dataset's own CSV reproduces the ML table exactly.

**Saved**
- Datasets are built in a separate managed Postgres (`synapseiq_derived`), with one schema `ds_<name>` each. Your source databases are only read.
- Each dataset becomes a workspace you own, with its own Synapse MCP server.
- The plan, row counts and match rates are stored as lineage in `_sources/datasets`.

**Why it helps:**
- **Analysts** can combine data that lives in different databases without writing SQL.
- **Data scientists** get clean, reproducible training data and the code to rebuild it.

If the merge repeats rows (for example population without a year), the preview warns: "N key values repeat… summarise or filter it".

**Synapse in this step: every new dataset gets its own Synapse server.**
- **The model only fills in a plan.** It names inputs, filters, aggregates, joins and the key. The server validates the plan and writes the SQL itself, in a separate managed Postgres; your databases are only read.
- **The new table is registered like a connected database**, so the Synapse CLI builds its server: `query_customer_360`. That's why you can ask it questions straight away, from the chat or from Claude.
- **Prepare for ML rebuilds the server** with `--discover`, so `query_customer_360_ml` appears too.

```mermaid
flowchart LR
  R[Combine ... called Customer 360] --> L[LLM fills JSON plan]
  L --> V[Server validates<br/>owner, no PII, names]
  V --> Pv[Preview: rows, match rate,<br/>repeat-key warning]
  Pv -->|Create| B[(managed Postgres<br/>ds_customer_360)]
  B --> S[Synapse build<br/>query_customer_360]
  S --> Ask[Ask it / Prepare for ML / CSV]
  Ask -->|Prepare| ML[(customer_360_ml)] --> S2[Synapse --discover<br/>+ query_customer_360_ml]
```

---

## 8. Overview

Open **Overview**. It shows:
- **This database / This dataset:** tables, withheld columns, Synapse tools, saved tools;
- **Pick up where you left off:** recent conversations (click one to reopen it);
- pinned answers and the getting-started checklist.

**Why it helps:** one look tells a returning user what's there and where they stopped.

**Synapse in this step:** the counts on Overview (tools for AI assistants, saved tools) come from the Synapse build record of this workspace.

```mermaid
flowchart LR
  W[(Workspace: tables, PII,<br/>Synapse build, saved tools)] --> O[Overview]
  J[(Chat journal)] --> O
  Pins[(Browser pins)] --> O
```

---

## 9. Conversations: history and summaries

| Prompt | You'll see |
|---|---|
| `summarize` | What was asked, what was found (with the numbers), and what needed attention, plus the sources. |
| `download conversation` | A Markdown file with every answer and its tables. |
| `show my conversations` | Past conversations. Click one to open it. |
| `new conversation` | A fresh thread. The previous one is in the left panel. |

In the left panel, each conversation's **⋯** menu has **Summarize**, **Rename**, **Pin** and **Delete**. Search finds old conversations by title.

**Saved:** `conversation_index` in the chat journal holds titles, pins and timestamps. Only you see your own conversations.

**Synapse in this step:** none. Summaries are written in your browser from the stored answers (`ui/web/narrate.js`), with no model call, so they can't invent numbers.

```mermaid
flowchart LR
  J[(conversation_turn)] --> S[Summary written in browser<br/>from stored rows]
  J --> M[Markdown download]
  I[(conversation_index)] --> L[Sidebar: open, rename, pin, delete]
```

---

## 10. Team: invite an analyst (row and column policy for real)

| Prompt | You'll see |
|---|---|
| `invite leo@chinook.example as analyst` | A confirmation card, then a sign-up link. |
| `who has access` | Priya (owner) and Leo (invited analyst). |

Sign out, then sign up as `Leo Martins` / `leo@chinook.example`. Leo lands in Chinook as an analyst:
- `what can I see` shows the analyst role, with no approvals and no unlocking.
- `Top 5 genres by revenue` gives the same governed answer as Priya's.

**Saved:** `_sources/members` (the invitation) and `_sources/memberships`. Access takes effect the moment Leo signs up with that address.

**Synapse in this step:** Leo talks to the *same* generated server, but `discover` returns only the tools his role allows, and every `call` carries his token. One server serves every person safely.

```mermaid
flowchart LR
  O[Owner: invite leo as analyst] --> M[(members)]
  M --> S[Leo signs up with that email]
  S --> R[Analyst role]
  R -->|MCP discover| T[Only allowed tools]
  T --> A[Same governed answers]
```

---

## 11. Curator (answers that improve themselves, safely)

1. On any answer, tick **Help improve answers** and mark it wrong (or **Correct answer**).
2. Open **Curator** and click **Run Curator**.

**You'll see** the four steps:
1. **Feedback:** someone marks an answer wrong.
2. **Proposal:** the failures become a fix (a definition, a verified query or a view).
3. **Test:** the fix is scored against the evaluation set.
4. **Review:** a reviewer approves it, and it rolls back by itself if accuracy drops.

**Saved:** feedback goes to the backend store (`feedback`, only with opt-in), and proposals and evaluations go to the Curator's store. Every version is kept.

**Why it helps:** quality improves from real use, but nothing changes without a test and a human.

**Synapse in this step: release rehearsals.**
- Before a reviewed change to a *protected* view goes live, SynapseIQ rehearses it in a throwaway copy of the backend, **through the Synapse connector**, and grades the result against a fixed answer key (`mcp_server/release.py`).
- Each Synapse call is recorded in the rehearsal's receipt.

```mermaid
flowchart LR
  F[Answer marked wrong<br/>opt-in] --> FB[(feedback)]
  FB --> C[Run Curator] --> P[Proposal:<br/>definition / query / view]
  P --> E[Evaluate on golden set<br/>rehearse via Synapse]
  E --> Rv{Reviewer}
  Rv -->|approve| Live[Live] --> Mon{Accuracy drops?}
  Mon -->|yes| RB[Automatic rollback]
```

---

## 12. Activity and Evaluation (trust)

- **Activity:** the audit trail, meaning who asked or did what, when, and the outcome, plus catalog changes such as unlocks and rebuilds.
- **Evaluation:** measured results from the result files:
  - the golden set, 96/96;
  - 20/20 attacks blocked;
  - 8/8 approval gates;
  - the real-world Chinook story, 17/17.

  The datasets journey (32/32) isn't on this page; its results are in `eval/results/datasets_journey.json`.

Prompt: `go to evaluation`.

**Why it helps:** claims are backed by checks anyone can rerun (`make evaluate`, `make real-world-demo`, `make datasets-check`).

**Synapse in this step:** Activity records every rebuild of the Synapse servers ("Catalog updated"). Evaluation's results run through the same Synapse-generated tools as the chat.

```mermaid
flowchart LR
  Every[Every question, tool call,<br/>decision, rebuild] --> Au[(Audit + catalog events)] --> Act[Activity]
  Runs[make evaluate / real-world-demo /<br/>datasets-check] --> Res[(eval/results/*.json)] --> Ev[Evaluation page]
```

---

## 13. Integrations (use it from Claude or Cursor)

**Prompt:** `create a token for Claude`

**You'll see** a card pointing to **Integrations**. Open it and create the token: you get a read-only personal token and a ready-to-paste MCP configuration. With it, Claude or Cursor calls the same governed tools, including your saved `revenue_by_country`.

**Saved:** only a hash of the token is stored (`access_tokens`). Tokens can't approve anything or run jobs.

**Why it helps:** the governed data goes wherever people already work with AI.

**Synapse in this step: the same servers, from Claude or Cursor.** Paste the configuration from Integrations into the AI tool.
- `python -m agent.synapse_stdio` serves a Synapse-generated server over stdio under your token: either the 7-tool `synapseiq_governed` server, or (with `--server`) the per-database server with `query_*` and saved tools.
- Tokens are read-only, and only a hash is stored.
- **Other Synapse modes used in this repo:**
  - **Custom mode** composes small internal functions into one tool, `governed_answer` (`automation/build_composed_tool.sh`, measured in `eval/one_vs_many.py`).
  - **`--smart-names`** has a model read each handler to name tools better (`automation/smart_names.sh`, results in `docs/demo/smart-names.md`).
  - **Hosted build:** the config is saved to your Synapse account and served by the official `@2ndbrainlabs-ai/synapse-mcp` runner (`automation/hosted_build.sh`). It needs a Synapse API key and wasn't used for this local demo.

```mermaid
flowchart LR
  T[Create token] --> H[(hash stored)]
  T --> Cfg[MCP config snippet]
  Cfg --> AI[Claude / Cursor]
  AI -->|stdio| SS[agent.synapse_stdio<br/>Synapse-generated server]
  SS -->|your token| B[Governed backend] --> D[(Your database, read-only)]
```

---

## 14. Docs

Open **Docs** (the last item in the navigation). It has a guide to every page and the architecture diagrams.

---

## Pages you won't see for a connected database

**Models** and **Pipelines & jobs** only appear in workspaces that have registered models or jobs. In the **Retail** sample workspace (workspace switcher, top left), show:
- **Models:** score inputs and check drift;
- **Pipelines & jobs:** a retrain job that waits for approval before running.

---

## Synapse by 2nd Brain Labs: judge Q&A (read straight from here)

**Which Synapse product?** The **Synapse CLI** from 2nd Brain Labs, npm package `@2ndbrainlabs-ai/synapse-cli`, pinned to **0.1.9** and run with `npm exec`. It turns an HTTP API (here, FastAPI routes) into an **MCP server**.

**Which mode?** **Local Auto**: `synapse build --local --auto --endpoints <routes>`.
- It is deterministic: it reads routes and docstrings and needs no model or account.
- `--discover` rescans after a change, adding new tools.

**Where is it used?**
1. **Agent connector:** `agent/synapse_auto_server.py` was generated from SynapseIQ's own backend. It's the MCP server (`synapseiq_governed`, 7 tools) that every chat answer goes through. CI regenerates it and fails if the committed file differs.
2. **One server per database:** connecting a database or creating a dataset runs the CLI on a generated API description. That gives one typed tool per table (`query_invoice`…), plus `run_readonly_sql` and `glossary`. Unlocking a table, saving a question as a tool, or preparing ML data reruns it with `--discover`.
3. **For external AI tools:** `agent.synapse_stdio` serves either server to Claude, Cursor or MCP Inspector under a personal token.
4. **Explored:** Custom mode (one composed `governed_answer` tool), `--smart-names`, and the hosted runner (`@2ndbrainlabs-ai/synapse-mcp`). Scripts are in `automation/`.

**Why don't calls show on the 2nd Brain Labs dashboard?** Local mode runs entirely on this laptop: we set `SYNAPSE_TELEMETRY=0`, and no model is called. A hosted build (`automation/hosted_build.sh`, which needs a Synapse API key) would register the server with their service.

**Is the generated code trusted with data?** No. The generated tools are thin passthroughs with no credentials and no SQL. SynapseIQ's connector adds the caller's token, correlation and idempotency headers. The backend enforces role, row scope, withheld columns, budgets and read-only SQL on every call. Approval decisions were deliberately not generated as tools.

**How fast?** A build takes about 0.4–1.5 s; Data & team → Synapse server shows each build's time and the tools it added.

**What does Synapse save us?** Hand-writing and maintaining an MCP server per database: tool names, JSON schemas and descriptions. When a schema changes, `--discover` updates the server automatically instead of someone editing code.

**Proof on screen:**
- the **"Via 2nd Brain Labs Synapse · N calls"** chip on every answer (hover it: `discover → glossary → call query_…`);
- the Synapse build history on Data & team;
- the server files under `.synapseiq/app/synapse_servers/`.

```mermaid
flowchart TB
  subgraph Build["Build time - Synapse CLI, Local Auto"]
    API[SynapseIQ backend routes] -->|synapse build| G1[synapseiq_governed<br/>7 tools - agent connector]
    DB[Each connected database / dataset] -->|API stub + synapse build| G2[Per-database server<br/>query_* tools]
    Change[Unlock / saved tool / ML prep] -->|--discover| G2
  end
  subgraph Run["Run time"]
    Chat[Ask Synapse chat] -->|MCP| G1
    AI[Claude / Cursor] -->|stdio + token| G1
    AI -->|stdio + token| G2
    G1 --> BE[Governed backend<br/>policy + read-only SQL]
    G2 --> BE
    BE --> PG[(Your databases)]
  end
```

---

## One-minute closing

1. Plain-English questions with checked answers, SQL and sources.
2. Personal data withheld and writes refused, by policy.
3. Every database gets its own 2nd Brain Labs Synapse MCP server, and saved questions become tools.
4. Merge databases, upload CSVs, and get ML-ready data with the code to rebuild it.
5. Everything is audited, measured, and drivable from the chat.
