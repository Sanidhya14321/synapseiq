# SynapseIQ codebase map

## Application and platform

| Area | Start here | Related code and contracts |
| --- | --- | --- |
| Chat and planning | [`ui/serve.py`](../ui/serve.py) | [`agent/`](../agent/) for LangGraph, analytics planning, and answer verification. The fixture planner renders SQL through [`analytics_sql.py`](../agent/analytics_sql.py). [`integrations/`](../integrations/) for Teams, Power BI, and ServiceNow. [Chat contract](../agent/CONTRACT.md) |
| MCP and query execution | [`mcp_server/app.py`](../mcp_server/app.py) | [`backend/`](../backend/) for adapters, identity, and record policy. [`storage/`](../storage/) for Postgres and SQLite persistence. [Backend contract](../backend/CONTRACT.md) |
| Curator | [`curator/app.py`](../curator/app.py) | [`curator/service.py`](../curator/service.py) for proposal review and rollback. [`automation/`](../automation/) for launch, schedules, and deployment commands. [Curator contract](../curator/CONTRACT.md) |
| Azure workloads | [`infra/`](../infra/) | [`synapse/`](../synapse/) for SQL definitions, seed data, pipelines, and Spark. [`functions/`](../functions/) for the Azure Function. [`ml/`](../ml/) for model tooling. [Synapse contract](../synapse/CONTRACT.md) |

## Test and runtime files

- [`tests/`](../tests/) contains service regressions, synthetic test inputs, live smoke commands, and end-to-end verification. Run the [Makefile targets](../Makefile) from the project root.
- [`eval/`](../eval/) contains evaluation code, fixed question suites, and [published evidence](../eval/results/README.md). Reports distinguish synthetic fixture results from live verification.
- Use `make setup` to provision Python environments under `.venv/`. The local launcher and acceptance runner put databases and logs under `.synapseiq/` by default or in the state directory you specify.

## Guides

- [Architecture](architecture.md), [configuration and accounts](configuration.md), [deployment](deployment.md), and [operations](operations.md)
- [Proposal coverage](coverage.md) and [product and pilot materials](product.md)
- [Review of 7 December 2026](review/2026-12-07.md): real-data run, Synapse status, stack assessment and market rating
- [Demo runbook](demo/runbook.md), [pitch slides](demo/slides.md), [judge Q&A](demo/judge-qa.md), and [offline replay](demo/offline-replay.md)
