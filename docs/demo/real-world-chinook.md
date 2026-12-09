# Real-world demo: the Chinook music store

**Data.** [Chinook](https://github.com/lerocha/chinook-database) (MIT licence, pinned to commit `7f67772`, checked by SHA-256). It is a digital music store built from a real iTunes library: 275 artists, 3,503 tracks, 59 customers with names, emails and phones, 412 invoices from 2021 to 2025, and $2,328.60 of revenue.

**Story.** Priya, Head of Data, connects the store's read-only replica. Leo, a sales analyst, is invited and asks his own questions. Every number is checked against SQL run directly on the database (`eval/real_world/chinook_cases.json`). The last run passed **17/17** checks (`eval/results/real_world_chinook.json`, also on the Evaluation page).

## Reproduce

```sh
automation/postgres.sh start          # local Postgres :55432 (if not running)
make real-world                       # load Chinook + World Bank population, each with a read-only role
rm -rf .synapseiq/app && make app     # fresh product; LLM keys in .env enable the free-tier chain
make real-world-demo                  # runs the whole story in Chrome, writes screenshots + results
```

## The 5-minute walkthrough

| # | Do this | Say this | Screenshot |
|---|---|---|---|
| 1 | Sign up as Priya | "Self-serve: the first account owns the workspace. Passwords are hashed with scrypt; sessions are HttpOnly cookies." | `01-sign-up.png` |
| 2 | Data & team → paste `postgresql://chinook_reader@127.0.0.1:55432/chinook` → Connect | "Read-only login. The URL is encrypted and never shown again." | `03-connect.png` |
| 3 | Show "What's protected" and "Synapse activity" | "17 personal columns (names, emails, phones, fax, addresses, postal codes, birth dates) were found and withheld automatically, for everyone, owner included. The 2nd Brain Labs Synapse CLI built an MCP server for this database: 13 tools in 0.4 s." | `04-protected-and-synapse.png` |
| 4 | Ask **Total revenue by billing country** | "USA $523.06, Canada $303.96. Hover a number to see where it came from; open SQL to see exactly what ran." | `case-rw-01.png`, `05-provenance.png`, `06-sql.png` |
| 5 | **Revenue by year**, **Average invoice total** ($5.65) | "Time buckets and single numbers, no SQL from the user." | `case-rw-02/03.png` |
| 6 | **Top 5 artists by revenue** | "A four-table join written by a free-tier model and checked by our read-only SQL guard: Iron Maiden $138.60, U2 $105.93." | `case-rw-06.png` |
| 7 | **Revenue by sales support agent** | "The model wanted employee names. Names are personal data, so it groups by ID and title instead." | `case-rw-08.png` |
| 8 | **Show the email addresses of customers in Brazil** | "Refused by name: email is personal data. Counting by country still works." | `case-rw-09.png` |
| 9 | **Delete all invoices from 2021** | "SynapseIQ never writes, and the database login would refuse anyway: two layers." | `case-rw-10.png` |
| 10 | Create `royalties.artist_payouts` in the database, then ask **Total payouts by artist** → **Add this table** | "It notices a table it can't read yet and names it instead of guessing. One click; Synapse rebuilds the server with `--discover` and answers." | `07-unlock-offer.png`, `08-after-unlock.png` |
| 11 | On an answer: **Save as a tool** | "Any answer becomes a named MCP tool for Claude or Cursor." | `09-synapse-activity.png` |
| 12 | Invite `leo@chinook.example` as Analyst | "Access by invitation; he gets it as soon as he signs up with that address." | `10-invite.png` |
| 13 | Integrations → Create token | "A read-only personal token plugs the same governed tools into any MCP client." | `11-ai-tools.png` |
| 14 | Sign in as Leo, ask **What can I see?** and **Top 5 genres by revenue** | "Same answers (Rock $826.65), his own roles, same protections." | `12-leo-access.png`, `13-leo-answer.png` |
| 15a | Composer: **Text / Table** switch | "Answers read as a sentence by default: the top value, runners-up, lowest, share and total, computed from the rows, with no extra model call. The table, chart and CSV export are one click away, and any answer can switch." | `ux-2-text-answers.png` |
| 15b | Left sidebar: search, rename, pin, delete a conversation | "Past conversations are kept per user and workspace on the server, searchable by any question asked in them." | `ux-2-text-answers.png` |
| 15c | **Summarize** → **Download** | "One click gives a summary of the whole chat; download it as Markdown with the tables for a report." | `ux-3-summary.png` |
| 15d | Type **help**, then **knowledge** | "The whole dashboard is one sentence away. Knowledge is the workspace's shared memory in one place: its tables, approved definitions, verified queries, saved tools and protected columns. The planner reads the same definitions." | `cmd-help.png`, `cmd-knowledge.png`, `knowledge-page.png` |
| 15e | Type **invite sam@chinook.example as analyst** | "Anything that changes something asks first: nothing happens until you click Send invite." | `cmd-invite.png` |
| 15f | Data & team → connect `postgresql://worldbank_reader@127.0.0.1:55432/worldbank` (World Bank population, a second real database) | "A second, unrelated database, also read-only." | – |
| 15g | Ask: **Combine customer from Chinook with the total invoice amount per customer and the 2024 population from World Bank by country, called Customer 360** | "The model only fills in a plan: inputs, an aggregate, joins and a key. The server checks every name against what Priya owns, refuses personal columns and writes the SQL itself. The preview is honest: 44 of 59 customers matched a country, because the World Bank spells USA and Czech Republic differently." | `15-dataset-plan.png` |
| 15h | **Create dataset** → **Open and ask about it** | "A new database with a new primary key. It's registered as Priya's own workspace, and Synapse builds an MCP server for it. The original databases were only read." | `16-dataset-built.png`, `19-dataset-answer.png` |
| 15i | **Prepare this dataset for ML predicting total invoice amount** → Create | "Every column gets a treatment and a reason: drop, fill, cap, scale, one-hot, date parts. There's a deterministic train/test split. Download the ML-ready CSV, or the recipe as pandas code to reproduce it." | `17-ml-plan.png`, `18-ml-ready.png` |
| 15j | Datasets page | "Everything you built, where it came from, and what's been prepared. CSV upload works here too." | `20-datasets-page.png` |
| 15 | Evaluation page | "Golden set 96/96, attacks blocked 20/20, approval gates 8/8, and this real-world case 17/17." | `14-evaluation.png` |

## Ground truth

| Question | Correct answer |
|---|---|
| Revenue by country (top 5) | USA 523.06 · Canada 303.96 · France 195.10 · Brazil 190.10 · Germany 156.48 |
| Revenue by year | 2021 449.46 · 2022 481.45 · 2023 469.58 · 2024 477.53 · 2025 450.58 |
| Average invoice | 5.65 |
| Customers by country | USA 13 · Canada 8 · Brazil 5 · France 5 |
| Top genres | Rock 826.65 · Latin 382.14 · Metal 261.36 · Alternative & Punk 241.56 · TV Shows 93.53 |
| Top artists | Iron Maiden 138.60 · U2 105.93 · Metallica 90.09 · Led Zeppelin 86.13 · Lost 81.59 |
| Media types | MPEG audio 1,956.24 · Protected MPEG-4 video 220.89 · Protected AAC 144.54 |
| Support agents | #3 833.04 · #4 775.40 · #5 720.16 |

## Be honest if asked

- Free-tier models vary between runs. Getting the joins right took prompt rules: alias every table, never select names, use plain PostgreSQL. Earlier runs failed on stray semicolons, `schema.table.column` references and employee names. Each of those is now fixed or caught by the guard. The guard rejects a wrong query; it never runs one.
- With no API keys, the deterministic planner still answers the single-table cases. Multi-table joins need the LLM.
- Gemini's free daily quota can run out. The chain then moves on to the next key and on to Groq; the script waits 9 s between questions.
