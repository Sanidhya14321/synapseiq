# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

SynapseIQ exposes Azure Synapse datasets and registered ML models as MCP tools. A LangGraph agent routes analyst questions to governed reads and pauses jobs for human approval; Chainlit/web UI shows answers with sources and SQL. The Curator proposes changes from opted-in failures, gets reviewer approval, evaluates, and rolls back candidates when accuracy drops.

## Commands

Python 3.12 + `uv` + Make. There are **four separate venvs** under `.venv/` (`backend`, `curator`, `chat`, `azure`) — run each test suite with its matching interpreter (see `Makefile`).

```sh
make setup              # create the four venvs
make dev                # run fixture check, then launch backend :8000, curator :8001, web :8002
make test               # curator, backend, experience, azure unit tests
make test-e2e           # integration tests against a running `make dev` stack
make test-web           # CSV unit test + node browser smoke test
make evaluate           # eval/run_eval.py with policy + approval fixtures
make fixture-acceptance STATE=.synapseiq/<new-dir> [PORT_BASE=8120]  # STATE must be a new path each run
make judge-proof STATE=.synapseiq/<new-dir> [PORT_BASE=8150]  # protected-release story -> receipt.json -> offline check
make live-check         # Azure checks + live verification
make real-data && make real-data-dev   # real UCI Online Retail II records on the local stack (ports 8230-8232)
make real-data-check    # with real-data-dev running: answers vs independent ground truth (9 checks)
make container-up       # same stack in Apple `container` (automation/container.sh); container-down stops it
                        # PORT_BASE=8100 make container-up if 8000-8002 are taken; it prints the test URL exports
```

Single test, e.g.: `.venv/backend/bin/python -m pytest -q tests/backend/test_x.py::test_name`. Experience tests need `-o asyncio_default_fixture_loop_scope=function`.

Local login at http://127.0.0.1:8002/ — users `reviewer` (Curator/approvals/ops), `analyst`, `south`, `operator`, `federated`; password `local-demo`. Chainlit UI at `/chat/`. Logs/state go to `.synapseiq/`.

## Architecture

- `ui/serve.py` — web + chat entry point. `agent/` — LangGraph graph, analytics planning, answer verification; fixture planner renders SQL via `agent/analytics_sql.py`. `integrations/` — Teams, Power BI, ServiceNow.
- `mcp_server/app.py` — MCP tools and query execution. `backend/` — adapters, identity, record policy. `storage/` — Postgres and SQLite persistence.
- `curator/app.py` + `curator/service.py` — proposal review, publication, rollback. `automation/` — launcher (`dev.py`), checks, schedules, deploy/release scripts, semantic packs (`packs/`).
- Azure: `infra/`, `synapse/` (SQL, seed data, pipelines, Spark), `functions/` (Azure Function), `ml/`.
- `eval/` — golden/red-team/holdout question sets and results; reports distinguish synthetic fixture results from live verification.

Suites can run back-to-back on one stack; e2e view assertions compare against the state before the test. To reset Apple-container state: `make container-down` + `container volume delete synapseiq-backend-state synapseiq-chat-state`.

Curator publication holds a per-workspace lock (`curator/service.py` `_lock`). An interrupted approval is resumed when the same reviewer clicks approve again (new decision IDs adopt the in-flight operation); a lock older than `CURATOR_LOCK_TTL_SECONDS` (900) can be taken over. Evaluations back off on per-minute rate limits (`EVAL_RATE_LIMIT_RETRIES`, default 2). The UI submits decisions with `background: true` (queued operation + `progress` polling via `automation/queue.py`); sync callers are unchanged. Publication evaluations are scoped by `eval.run_eval.scope_cases` (`CURATOR_EVAL_SCOPE=full` disables). `/curator/proposals` returns every version of each proposal; the UI keeps the latest per id.

Per-minute guardrails: non-evaluators get 60 tool calls and 120 discoveries per minute; one web smoke run uses ~95 reviewer discoveries, so many smoke runs within a few minutes will hit 429 (by design). Eval code (`run_suite`, `policy_suite`) waits out rate-limit windows via `rate_limited_retry`. Curator reuses an identical pending/in-flight proposal instead of duplicating it when a pack is re-staged. Verified queries (`examples` record kind, `example` proposal type) flow: UI/`POST /v1/examples` → proposal → reviewer approval → evaluator dry-run → served in `/glossary` `examples` (filtered by table access) → `agent/planner.py` `similar_examples`. SQL guard (`mcp_server/query.py` `fallback`) rejections carry `details.hint`/`did_you_mean` (readable columns only) and `agent/graph.py` routes them back to the planner once (`replan`). Recommendations: `agent/runtime.py` `Experience.recommendations` (dry-planned, cached 10 min) → `/v1/chat/{ws}/recommendations` and the web Ask view chips. Value profiles: `backend/adapters.py` `profile_values` (fixture only) → catalog `values` (dropped for PII) → tool `column_values` (withheld for row-scoped callers) → planner `PROFILED_VALUES` contextvar. The PII scrubber (`backend/records.py` `scrub_text`) must not touch UUIDs — it used to corrupt ~1% of them, breaking replayed IDs. Backend, Curator and chat log rejected requests (`request failed ... code=`; backend also `invalid record ... reason=`) — check these first when debugging 4xx.

Agent tool transport: `agent/gateway.py` routes discovery and execution through `agent/synapse_connector.py`, which hosts `agent/synapse_auto_server.py`, the unedited output of the 2nd Brain Labs Synapse CLI (regenerate or check with `automation/build_synapse_connector.sh [--check]`, which CI runs). The connector swaps the generated module's `requests` for a stand-in that adds the caller's bearer, correlation and idempotency headers. `SYNAPSEIQ_TOOL_TRANSPORT=mcp` uses native MCP. `python -m agent.synapse_stdio` serves the same generated server over stdio to external MCP clients under one caller's token (`SYNAPSEIQ_TOKEN[_FILE]`). Planner: `SYNAPSEIQ_PLANNER=demo|azure|openai` (`agent/planner.py` `make_planner`). `watch_tools` (list-changed notifications) is always native. Don't hand-edit the generated file: change the backend route or docstring and regenerate.

Protected views (workspace `protected_views`; fixture `copilot_views.v_net_by_region`): `mcp_server/release.py` rehearses a candidate in a disposable side backend through the Synapse connector and grades it with `eval/release_oracle.py` (suite/seeds in `eval/release/`, digests frozen; changing them invalidates rehearsals and receipts). `check_release` runs inside the catalog transaction and refuses fixture view events without a valid `release` binding. Curator statuses `rehearsing`/`ready_for_review`/`rehearsal_failed`/`stale`; the stager (`steward`) can't approve. Transitions: `curator/CONTRACT.md`. `SynapseConnector` targets are per-call (`TARGET` contextvar + sentinel URL); `TRACE` collects generated-server calls into `transport_trace`.

Fixture mode uses synthetic SQLite data, stub scoring/job adapters, and a deterministic planner, but still exercises services over HTTP and MCP.

Service contracts are authoritative for interfaces: `agent/CONTRACT.md`, `backend/CONTRACT.md`, `curator/CONTRACT.md`, `synapse/CONTRACT.md`. More docs: `docs/README.md` (codebase map), `docs/architecture.md`, `docs/deployment.md`, `docs/operations.md`.
