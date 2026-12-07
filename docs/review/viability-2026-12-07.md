# SynapseIQ viability and usability review, 7 December 2026

The question: if someone wanted to use SynapseIQ today, could they? Who is it for, what does it give them that they can't get elsewhere, and how does it become the way they work with their data rather than one more tool? Everything below was checked by running it locally.

## 1. Who it is for

| User | Their problem | What they need from a product |
| --- | --- | --- |
| **Business user or analyst** at a 20–500 person company with data in PostgreSQL | Waits days for a data team or a dashboard to answer a simple question | Ask in plain English; trust the number; no SQL |
| **Developer or data person using AI assistants** (Claude, Cursor, ChatGPT) | Wants the assistant to read company data, but can't hand it a database password | A safe, scoped connection the assistant can use |
| **Data owner or engineer** | Doesn't want PII, other teams' rows, or runaway queries leaking through "AI" | Policy enforced on the server, audit, approvals, change review |
| **Regulated team** (finance, health, retail with customer data) | Can't let a metric definition change silently | Reviewed, rehearsed, reversible metric releases |

The generic user base is the first two rows. The last two are the buyers who say yes. SynapseIQ has always been strong for the buyers. This review is about the users.

## 2. Usability before this review (measured)

| Step a new user takes | Result before |
| --- | --- |
| Use their own PostgreSQL database | Hand-write a workspace manifest, PII list, grants JSON and environment variables |
| Ask a plain-English question on that database | **Mostly failed.** The local planner's phrase rules were written for the retail demo. "Total amount by status" was planned against a retail table and denied. 1 of 5 typical questions answered |
| Ask something vague ("How are we doing?") | An open question back ("Which dataset and metric should I use?"), with no options |
| Use SynapseIQ from Claude or Cursor | Possible, but only with demo tokens or a short-lived Entra token copied by hand |
| Know why a number is scoped or smaller than expected | Not shown |

The governance core worked. The front door didn't.

## 3. What was built in this review

Each item was run end to end and is covered by a test.

1. **`make connect URL=postgresql://…`: bring your own database in one command** (`automation/connect.py`).
   - Discovers schemas and tables.
   - Flags personal-data columns (email, phone, name, address, birth date, card and ID numbers) as PII, so they are withheld everywhere.
   - Warns when the role can write, and prints the SQL for a read-only role.
   - Writes the manifest, grants and environment, then starts the stack.
   - Test: `tests/e2e/test_connect_database.py`. It creates a database SynapseIQ has never seen (invoices and customers), connects it, starts the stack like a user would, and checks five plain-English answers against direct SQL, plus PII refusal. It runs in `make test`, and in CI against PostgreSQL 17.
2. **Schema-driven planning for any database, without an LLM** (`agent/schema_planner.py`). When the phrase rules don't apply, the planner reads the caller's own tool schemas:
   - table names, groupable and summable columns
   - date columns for daily, weekly, monthly, quarterly and yearly trends
   - profiled values for filters ("for paid invoices")
   - top-N ordering

   Typical questions on the connected test database went from 1 of 5 to **5 of 5 correct**, with "Average amount for paid invoices" also answered correctly. Retail behaviour is unchanged (evaluation 96/96).
3. **"Did you mean" choices for unclear questions** (`agent/graph.py` `clarify_choices`).
   - Up to four rephrasings built from the caller's schema.
   - Each one is dry-planned before it is offered, so it is answerable under that caller's access. The South analyst gets "by country", not "by region".
   - One click asks it.
   - Grounded in AmbiSQL (2025), CLARITY (ACL 2026) and BIRD-Interact work, which find that concrete clarification options beat open questions.
4. **Personal access tokens and "Use SynapseIQ in your AI tools"** (Integrations page).
   - Create a read-only, expiring, revocable token, stored only as a hash.
   - Get a ready-to-paste configuration for Claude Desktop, Cursor and Windsurf, plus a `claude mcp add` command, all launching the **2nd Brain Labs Synapse-generated server** (`agent/synapse_stdio.py`).
   - A token carries the owner's *current* row scope and PII rules. It can never approve, run jobs or mint tokens.
   - Tested by a real MCP client over stdio (`tests/e2e/test_mcp_client.py`, part of acceptance): six tools listed, South-only rows, refused after revocation.
5. **Access shown on every answer**: *Only Region = South*, *3 personal columns withheld*, *Capped at 100 rows*. Built earlier today, it addresses the trust findings in the 2025 user studies below.
6. **"Changed since you pinned it"**: a re-run pinned answer shows which values moved and why (definition, query, access or data). Also built earlier today.

## 4. The USP, and how SynapseIQ becomes the medium

**USP: answers you can trust from any AI tool, under your own access.** Other tools either answer well but govern weakly (open-source text-to-SQL), or govern well but only inside their own platform (Genie, Cortex, Fabric). SynapseIQ governs on the server and then **lets the same governance travel**, through the Synapse-generated MCP server, into whatever assistant the user already works in. Every answer shows:
- the SQL
- the sources
- the access policy applied
- the definition release that served it
- what changed since last time

**How it becomes the medium.** A company connects its database once (`make connect`). Each person then:
- asks in the web workspace, or
- creates a token and keeps asking from Claude, Cursor or their own scripts.

Definitions improve through the Curator (reviewed, rehearsed, rolled back if worse). Every new assistant a team adopts plugs into the same governed tools, and that is the moat.

## 5. Research used

**Comparable open-source projects and products**
- [Wren AI](https://github.com/Canner/WrenAI): semantic layer, MCP server, dry-plan validation. Its row-level security is in the paid/hosted tier.
- [Vanna](https://ossinsight.io/analyze/vanna-ai/vanna): retrieval of example SQL.
- [Cube](https://cube.dev/articles/semantic-layer-for-ai-agents-2026) and the [dbt MCP server](https://docs.getdbt.com/blog/semantic-layer-vs-text-to-sql-2026?version=1.12): semantic layers exposed over MCP.
- [db-mcp](https://glama.ai/mcp/servers/@anupom/db-mcp) and [DB Query Guard](https://mcpservers.org/servers/clauxel/db-query-guard-mcp): query guards.
- [Julius, Hex, Fabi](https://www.fabi.ai/blog/best-ai-data-analysis-tools-for-startups-in-2026): self-serve AI analysts. Their onboarding norm is connect, then ask within minutes, with a free tier.
- Hosted MCP servers with OAuth ([Mixpanel, Pendo, Snowflake; WorkOS overview](https://workos.com/blog/everything-your-team-needs-to-know-about-mcp-in-2026)). Remote MCP with OAuth is now the expected way to hand data to assistants.
- [2nd Brain Labs Synapse CLI](https://context7.com/2ndbrainlabs-ai/synapse-cli-ts/llms.txt?tokens=10000) also offers a *hosted* MCP mode (`synapse init` with an API key), alongside the local Auto mode SynapseIQ uses.

**Papers**
- [AmbiSQL](https://arxiv.org/html/2508.15276v1) (2025): detect ambiguity, then ask multiple-choice clarifications. → "Did you mean" choices.
- [CLARITY, ACL 2026 Industry](https://aclanthology.org/2026.acl-industry.86/): systems detect ambiguity but fail to localise it; accuracy drops under multi-facet ambiguity. → options are built from the exact schema elements and validated.
- [Clarification in text-to-SQL agents, VLDB 2026 AIDB workshop](https://www.vldb.org/2026/Workshops/VLDB-Workshops-2026/AIDB/aidb26_10.pdf): asking beats guessing, with 3–7 points of task success on BIRD-Interact.
- [Natural Language Interfaces for Databases: What Do Users Think? (2025)](https://arxiv.org/html/2511.14718v1): errors and ambiguity erode non-expert confidence. → access, definition and change disclosure on every answer.
- [Algorithm transparency in text-to-SQL explanations (2024)](https://arxiv.org/html/2410.16283v2): medium transparency kept trust best. → a one-line plain-English SQL explanation, with the full SQL one click away.
- [SQLucid, UIST 2024](https://www.arxiv.org/pdf/2409.06178) and [cell-level provenance for non-experts](https://arxiv.org/pdf/1808.04614): step explanations and provenance. → the roadmap item below.

## 6. What is still missing for a real public launch (honest list)

1. **Hosting.** Sign-up, connecting a database from the browser, encrypted connection secrets and invites now exist (sections 8 and 9). A public SaaS still needs:
   - a hosted deployment with TLS
   - per-tenant isolation of the application store (today one deployment is one organisation)
   - Google sign-in, email verification and password reset (these need an email-sending provider)
   - an outbound network policy for user-supplied database URLs (a hosted service must not let users reach its internal network)
2. **Remote MCP over HTTPS with OAuth**, so Claude.ai or ChatGPT can connect without a local process. The backend already serves native streamable-HTTP MCP. What's missing is an OAuth authorization server and the Synapse CLI's hosted mode.
3. **An LLM planner evaluated on a broad question set** (BIRD-style), for joins and phrasing the schema planner can't handle. The OpenAI-compatible planner is wired in but has not been evaluated on a broad question set.
4. **Cross-table questions on new databases** ("top customers by invoice amount" needs a join). The schema planner answers single-table questions; joins need relationships or the LLM planner.
5. **More warehouses** (Snowflake, BigQuery, MySQL), **streaming answers** and **OpenTelemetry tracing**.

## 7. Rating

| | Morning of 7 Dec | After the redesign and features (now) |
| --- | --- | --- |
| Product, for a company with PostgreSQL, run by a technical person | 7/10 | **8.5/10** |
| Product, for a non-technical person signing up alone | 3/10 | **7.5/10** (sign up, sample, connect from the browser, invite; only hosting is missing) |
| Governance and change safety vs market | 9/10 | **9.5/10** |
| Usability and UX | 5/10 | **8.5/10** |
| 2nd Brain Labs Synapse usage | 6 generated tools inside the agent | **The agent, external MCP clients with self-issued tokens, and release rehearsals all go through it** |
| Hackathon or portfolio entry | 9.5/10 | **9.5/10** |

**Verdict: viable now** for its real first market: a team with a PostgreSQL database and someone who can run one command, who wants trustworthy plain-English answers inside the web UI *and* inside the AI assistants they already use. With `make app`, one person on a laptop or a small server can run the whole product: sign up, connect a database in the browser and invite the team. **Not yet viable** as a public multi-tenant SaaS: item 1 above (hosting, tenant isolation, email flows) is the gap, and item 2 is close behind it.

## 8. Added after the review: self-serve sign-up

`make connect URL=… SIGNUP=all` (or `SIGNUP=yourcompany.com`) opens email sign-up on the sign-in page. The flow, run in Chrome and in `tests/e2e/test_connect_database.py`:
1. Someone opens the page and creates an account.
2. The first account becomes the workspace owner; colleagues who sign up later join as analysts.
3. They land on their workspace and ask: "Total amount by status" returned the same totals as direct SQL.
4. From Integrations, they can mint a token for Claude or Cursor.

Sign-out ends the session, and a wrong password is refused without revealing whether the account exists.

Security choices:
- Passwords are hashed with scrypt.
- Sessions are opaque bearers, stored only as hashes, that expire after 12 hours.
- Sign-up and login are rate-limited.
- The owner is elected inside one transaction, so two simultaneous first sign-ups can't both become owner.
- Account grants pass through the same policy engine as configured users, so row scope, PII rules and tokens all apply unchanged.

![Create your account](../demo/media/signup.png)

## 9. Added after the review: one product for every user

The goal was to serve every kind of user without diluting the core idea, *governed answers from your data, wherever you ask*. So every addition is a way into that same loop, not a new product area.

| User | Before this round | Now, all in the browser after `make app` |
| --- | --- | --- |
| Non-technical newcomer | Needed someone to run `make connect` | Sign up, ask the shared sample, then a **Get started** checklist |
| Team lead | Edited grants JSON to add people | **Invite by email** as analyst or owner; access applies at sign-up |
| Database owner | Terminal command with a URL | **Data & team** page: paste a URL. PII is withheld, the URL is encrypted, and a warning appears if the login can write |
| Analyst | Same | Same, plus explanations that read as English ("groups by month of issued_on") |
| Developer or AI user | Token page | Same, plus the checklist points there |

Checked end to end:
- `make test-product` drives Chrome through the full journey. A new person signs up, connects a database the stack has never seen, asks "Monthly total amount", and invites a teammate. The teammate signs up and lands in the shared workspace.
- `tests/backend/test_accounts.py` covers:
  - a bad URL, refused with a readable reason
  - PII detection
  - URLs that are never returned
  - membership and invites
  - restart persistence
  - owner-only disconnect
  - tokens that can't manage people
- The 70-second walkthrough video was re-recorded from this flow (`automation/record_product.cjs`).

![Get started](../demo/media/get-started.png)
