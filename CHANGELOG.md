# Changelog

Notable changes. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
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
- `COUNT(*)` in read-only SQL was always refused as `pii_policy`: sqlglot 28 keeps None-valued slots on `Star`. Regression test added.
- A duplicate `schedule` UI action handler silently disabled the Curator digest **Run now** button (caught by the browser smoke test).
- The PII scrubber corrupted about 1% of UUIDs in automation notices, which caused digest 422s.
- Curator publication lock stuck after an interrupted approval: approvals now resume, and stale locks can be taken over after a TTL.
- Re-staging a pack duplicated open proposals.
- Negative `latency_ms` after a wall-clock step.
- CI chat startup crash from opentelemetry 1.46 (pinned to 1.45.2).

## [0.1.0] - 2026-12-03

- Initial fixture stack: MCP backend, LangGraph agent, Chainlit and web UI, Curator with evaluation and rollback, Azure infrastructure templates.
