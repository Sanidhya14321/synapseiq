# SynapseIQ

**Governed answers from your PostgreSQL warehouse, served as MCP tools through 2nd Brain Labs Synapse.**

Ask a question in plain English. SynapseIQ answers it from approved tables and reviewed views, and attaches a receipt to every answer: the exact SQL, its sources, the release that served it and the policy checks it passed. Role, row scope, PII and cost policy are enforced by the backend on every call, whatever client asks. Metric definitions change only through rehearsed, two-person releases.

![SynapseIQ walkthrough: governed Ask, a gross-as-net release blocked by private rehearsal, the corrected release approved by a second reviewer, and row-scoped answers](docs/demo/media/synapseiq-demo.gif)

[Watch the 2-minute walkthrough (MP4)](docs/demo/media/synapseiq-demo.mp4) · [Slides](docs/demo/SynapseIQ.pptx) · [Architecture](docs/architecture.md) · [Technical review](docs/review/2026-12-07.md) · [Viability review](docs/review/viability-2026-12-07.md)

## Quick start

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and Make. No cloud account or API key.

```sh
make setup      # three venvs under .venv/
make dev        # backend :8000, Curator :8001, web :8002
```

Open http://127.0.0.1:8002/ and sign in as `reviewer`, `analyst`, `south`, `operator` or `federated` (password `local-demo`).

**On real data** (public UCI Online Retail II, 6,341 orders, in a local PostgreSQL 17):

```sh
make real-data && make real-data-dev   # web UI on http://127.0.0.1:8232/
make real-data-check                   # second shell: 10 answers checked against independent ground truth
```

**On your own PostgreSQL database** (use a read-only role):

```sh
make connect URL=postgresql://reader@localhost:5432/yourdb   # finds tables, withholds PII columns, starts on :8262
```

Add `SIGNUP=all` (or `SIGNUP=yourcompany.com`) to open email sign-up instead of the demo users: the first account becomes the workspace owner, and later ones join as analysts.

Then ask "Total amount by status" or "Monthly revenue". Answers come from your own schema, with no model or API key needed. To keep asking from Claude, Cursor or Windsurf, open **Integrations → Use SynapseIQ in your AI tools**, create a read-only token and paste the generated configuration.

## What you get

| | |
|---|---|
| ![Overview](docs/demo/media/overview.png) | ![Answer with receipt](docs/demo/media/answer.png) |
| **Overview.** What this caller may see, and nothing else. | **Ask.** Chart, ledger table, SQL, explanation, sources and actions on every answer. |
| ![Rehearsal blocked](docs/demo/media/rehearsal-blocked.png) | ![South user](docs/demo/media/ask-south.png) |
| **Protected release.** A gross-as-net metric is caught by private rehearsal before it goes live. | **Row scope.** The South analyst gets the same tool and sees only South. |
| ![Did you mean](docs/demo/media/did-you-mean.png) | ![Use in your AI tools](docs/demo/media/ai-tools.png) |
| **Did you mean.** Verified options instead of an open question. | **AI tools.** A read-only token and a ready-to-paste MCP configuration. |

- **Governed MCP tools.** Each authorized dataset and model is a typed tool, with `time_grain` buckets (day, week, month, quarter). A sqlglot-guarded read-only SQL fallback returns correction hints.
- **Human approval.** A LangGraph agent pauses costly jobs (scoring, pipelines, write-back) until an approver decides.
- **Safe improvement.** Verified queries, glossary terms and views reach the agent only through Curator proposals: reviewed, evaluated against a golden set and rolled back automatically if accuracy drops.
- **Protected releases.** Reviewed views are rehearsed in a disposable backend against an independent oracle. A different reviewer approves, and activation is compare-and-set.
- **Did you mean…?** An unclear question gets up to four one-click rephrasings. Each one is dry-planned under your access before it is offered, so every option answers.
- **Your AI tools, governed.** Personal access tokens (read-only, expiring, revocable) plug Claude, Cursor or any MCP client into the 2nd Brain Labs Synapse-generated server, with your row scope and PII rules.
- **Any PostgreSQL database.** `make connect` discovers it. The planner reads its schema for totals, counts, averages, filters, top-N and daily to yearly trends.
- **Access shown on every answer.** Each result says which policy shaped it: *Only Region = South*, *3 personal columns withheld*, *Capped at 100 rows*. A row-scoped total can't be mistaken for the workspace total.
- **Why did this number change?** Pin an answer and SynapseIQ keeps a snapshot of what produced it. On re-run it shows each value that moved and attributes the move to a new metric release, a glossary version, different SQL, different sources (your access changed) or new data. Text-to-SQL tools can't do this, because their answers aren't bound to a definition revision.
- **Everyday tools.** Pinned answers, scheduled reports, alerts, CSV and Power BI export, and Teams/ServiceNow hooks.

## Built on 2nd Brain Labs Synapse

The agent's entire tool path runs through an MCP server **generated by the [2nd Brain Labs Synapse](https://2ndbrainlabs.ai/synapse) CLI** from the backend's own routes: `agent/synapse_auto_server.py`, with the tools `workspaces`, `discover`, `call`, `glossary`, `list_approvals` and `get_approval`.

- The file is the CLI's unedited output, and CI fails if it drifts. Check it with `automation/build_synapse_connector.sh --check`.
- `agent/synapse_connector.py` hosts it per caller, adding identity, correlation and idempotency headers, so every call still passes backend policy. Answers carry a `transport_trace` of the calls made.
- Approving stays off MCP on purpose: an agent must not approve its own paused job.

**Use it from any MCP client** (Claude Desktop, Claude Code, Cursor, MCP Inspector):

```json
{"mcpServers": {"synapseiq": {"command": "/path/to/repo/.venv/chat/bin/python", "args": ["-m", "agent.synapse_stdio"],
  "cwd": "/path/to/repo", "env": {"SYNAPSEIQ_BACKEND_URL": "http://127.0.0.1:8000", "SYNAPSEIQ_TOKEN": "dev-analyst"}}}}
```

Use `SYNAPSEIQ_TOKEN_FILE` for real tokens.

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

**Planner.** The local default is deterministic. To use an LLM, set `SYNAPSEIQ_LLM_MODEL` and `SYNAPSEIQ_LLM_BASE_URL` (for example Ollama at `http://127.0.0.1:11434/v1`). To use your own warehouse, point `SYNAPSEIQ_WAREHOUSE_URL` at it with a read-only role. See [configuration](docs/configuration.md) and [deployment](docs/deployment.md).

## Proof

| Check (7 December 2026) | Result |
|---|---|
| Unit tests (`make test`), including PostgreSQL warehouse parity | 99 passed |
| Fixture acceptance: end-to-end, held-out evaluation, browser smoke test | 15/15, 96/96, passed |
| Policy red team | 20/20 attacks blocked |
| Protected release story (`make judge-proof`), receipt verified offline | 13/13 |
| Real data on PostgreSQL (`make real-data-check`) | 10/10 match ground truth |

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
