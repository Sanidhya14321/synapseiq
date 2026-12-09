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

1. Go to http://127.0.0.1:8002/, click **Create an account**, and sign up as `Priya Shah` / `priya@chinook.example` / any password.
2. Go to **Data & team**, then **Databases**. Name it `Chinook`, paste the Chinook URL, then click **Connect database**.

**You'll see** SynapseIQ open the new Chinook workspace. Show the **What's protected** tab: 17 personal columns (names, emails, phones, fax, addresses, postal codes, birth dates) are withheld for everyone, the owner included. Then show the **Synapse server & saved tools** tab: the 2nd Brain Labs Synapse CLI generated an MCP server for this database.

**Saved**
- The connection is encrypted (Fernet) in the backend store (`_sources/sources`).
- You become the owner of the workspace (`_sources/memberships`).
- The generated server lives under `.synapseiq/app/synapse_servers/`, and its build history is in `_sources/servers`.

**Why it helps:** one read-only URL turns a database into a governed, AI-ready workspace. SynapseIQ never writes to your database.

> If asked why the 2nd Brain Labs dashboard shows no calls: builds run with `synapse build --local` on this machine, so nothing is sent to their service. Every answer still goes through the generated server (see the **Via 2nd Brain Labs Synapse** chip on answers).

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

---

## 4. Privacy and refusals (governance in the chat)

| Prompt | You'll see |
|---|---|
| `what's protected` | The 17 withheld columns. |
| `Show the email addresses of customers in Brazil` | A refusal: email is personal data, withheld for everyone. |
| `Delete all invoices from 2021` | A refusal: SynapseIQ only reads data. |
| `what can I see` | Your role, row scope and withheld columns. |

**Why it helps:** safety comes from policy, not from a careful prompt. The model can't reach data the person isn't allowed to read.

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

---

## 6. Knowledge (what this workspace knows)

**Prompt:** `knowledge`, or open **Knowledge** in the navigation.

**You'll see** the tables, approved definitions, verified queries, saved tools (`revenue_by_country`) and protected columns, all in one place.

**Saved:** nothing new. It's assembled from the glossary, examples, access and saved tools.

**Why it helps:** the planner uses the same definitions, so what people read is exactly what answers use.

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

---

## 8. Overview

Open **Overview**. It shows:
- **This database / This dataset:** tables, withheld columns, Synapse tools, saved tools;
- **Pick up where you left off:** recent conversations (click one to reopen it);
- pinned answers and the getting-started checklist.

**Why it helps:** one look tells a returning user what's there and where they stopped.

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

---

## 13. Integrations (use it from Claude or Cursor)

**Prompt:** `create a token for Claude`

**You'll see** a card pointing to **Integrations**. Open it and create the token: you get a read-only personal token and a ready-to-paste MCP configuration. With it, Claude or Cursor calls the same governed tools, including your saved `revenue_by_country`.

**Saved:** only a hash of the token is stored (`access_tokens`). Tokens can't approve anything or run jobs.

**Why it helps:** the governed data goes wherever people already work with AI.

---

## 14. Docs

Open **Docs** (the last item in the navigation). It has a guide to every page and the architecture diagrams.

---

## Pages you won't see for a connected database

**Models** and **Pipelines & jobs** only appear in workspaces that have registered models or jobs. In the **Retail** sample workspace (workspace switcher, top left), show:
- **Models:** score inputs and check drift;
- **Pipelines & jobs:** a retrain job that waits for approval before running.

---

## One-minute closing

1. Plain-English questions with checked answers, SQL and sources.
2. Personal data withheld and writes refused, by policy.
3. Every database gets its own 2nd Brain Labs Synapse MCP server, and saved questions become tools.
4. Merge databases, upload CSVs, and get ML-ready data with the code to rebuild it.
5. Everything is audited, measured, and drivable from the chat.
