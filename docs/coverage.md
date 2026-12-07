# Proposal coverage

> **Note (7 December 2026):** this page records the original Azure-based proposal. Azure Synapse, Spark, Functions and Bicep were removed in `6ccd8bd`; the warehouse is now PostgreSQL (`backend/warehouse.py`) and the agent reads through the 2nd Brain Labs Synapse-generated server. Rows that mention Azure describe that earlier design; see [architecture](architecture.md) for the current one.

Owners refer to the four implementation workstreams. Fixture evidence uses synthetic providers. Azure evidence requires a deployed environment and configured identities. A check marked pending requires the external dependency in the verification column.

## Workflows and controls

| Proposal | Owner | Implementation and evidence |
| --- | --- | --- |
| §6–7A, dataset discovery, publication and removal | Azure, backend, chat | `pl_ingest_returns`, `pl_remove_returns`, authenticated refresh, live catalog and push invalidation. `tests/e2e/test_fixture_stack.py` verifies synthetic visibility and same-event replays. Native pipeline timing pending the authorized Azure exercise. |
| §6–7B, raw file onboarding and removal | Azure, backend | Event Grid and allowlisted Parquet views. Fixture test exercises asset lifecycle with authenticated catalog events. Inspect upload, Event Grid delivery, view creation and deletion with `live_verify --exercise`. |
| §6–7C, model registration and prediction | Azure, backend, chat | Spark workload, sealed model signature, registered version, inline and approved batch scoring. Azure model/workflow tests use doubles at Azure boundaries. Fixture score and approval are exercised through HTTP. Live registration, Spark and result table verification pending. |
| §7D, drift and rescoring | Azure, backend, chat | PSI by feature, catalog drift event, scoped approval and job status. Synthetic drift job and approval replay tested. Use the actual drift notebook and approved batch or rescore in the exercise manifest. |
| §8, Nightly Curator and launch on demand | Curator, Azure, chat | Opted-in feedback and telemetry window, local clustering, Azure OpenAI embeddings and Spark route, candidate diagnosis, review, publication, rejection and rollback. Fixture tests cover storage, tool discovery and automatic regression. Azure needs embeddings, Spark, managed identity and the scheduler. |
| §8, validation and versioning | Curator, Azure, backend | Structured aggregate definition and dry-run, append-only proposal and metadata versions, idempotency keys, rollback history and post-change evaluation. Automated fixture audit tracks the proposal, operation and event IDs. Dedicated materialization remains a separate capacity decision. |
| §9, workspace scope, identity and SQL policy | Backend, Azure | Authorized catalog, authenticated requests, read-only SQL tree and output policy, row scope, OBO or scoped workload identity. Local SQL tests and actual MCP transport tests cover the application boundary. Live Entra, RLS semantics, private network admission and masking require the synthetic Azure tenant exercise. |
| §9, cost, rate and approvals | Backend, Azure, chat | Typed limits, SQL guard, fixed estimate inputs for jobs, job plan and revision-bound approval, job replay, throttling. Test coverage records counts rather than a universal security statement. Azure estimates and actual billing remain pending. |
| §9, audit, privacy and operations | All | Scoped records and IDs, access and job audit, review history and logs, opt-in curator semantics. Azure Monitor retention, tenant access, recovery and cost require authorized deployment verification. |
| §10–11, deployment stack | Azure, backend, chat, Curator | Bicep, Synapse/Function artifacts, Postgres record storage, agent/UI image, native fixture start and Docker composition. Static Bicep compile is exercised. CI/CD dispatch and Docker runtime depend on the target checkout and engine. |
| §12, execution quality | Curator | 32 sealed cases, explicit reference SQL/model execution, tolerance, per-mode and per-tier scores, median latency, baseline/candidate/restored and publication-to-newly-correct. Measured reports are under `eval/results/`. Azure evaluation and thumbs-up rate require real workspace usage and pilot feedback. |

## Roadmap

| Horizon | Owner | Evidence and dependency |
| --- | --- | --- |
| Teams bot and approval cards | Chat | Adapter and card tests. Approve the Teams app registration, SSO scope and tenant installation before bot transport verification. |
| Power BI generation from chat | Chat | Authorized PBIP ZIP from the answered request. Fixture E2E tests the download. Open the project in a licensed Power BI Desktop environment for pilot verification. |
| Scheduled insight digests | Curator, Azure, chat | Synapse schedule and on-demand controller. Fixture E2E checks persisted output. Live scheduler and delivery through workspace activity require the Azure topology. |
| Fabric warehouse | Azure, backend | Workspace configuration and scoped SQL adapter. Validate warehouse grants, tenant endpoints and Fabric data comparison in a provisioned workspace. |
| Purview | Azure, backend | Catalog lineage and classification configuration. Verify tagged assets with an authorized catalog and managed identity. |
| Governed write-back | Azure, backend, chat | Allowlisted operation through the same job approval and audit contract. Exercise the deployment-specific template on synthetic data before enabling. |
| Proactive anomaly alerts | Curator, Azure, chat | Typed rule evaluation, activity, stable schedule run and event. Fixture E2E checks triggered output. Live rules require a scoped read identity and review. |
| Multi-workspace federation | Backend, chat | Per-actor workspace enumeration and bounded cross-workspace reads. Fixture tests verify isolation and explicit allowed scope. Live verify with a second Synapse or Fabric workspace. |
| Natural-language pipeline authoring | Chat, backend, Azure | Planner routes to a structured scheduled pipeline template, independently governed, never arbitrary pipeline code. Native pipeline and trigger creation require Azure RBAC and smoke verification. |
| Shareable industry semantics | Curator | Versioned retail and BFSI packs. Import creates reviewable proposals only for catalog sources. External marketplace submission remains a product dependency. |

## Deliverables

| Proposal section | Artifact |
| --- | --- |
| §5, architecture | [Architecture and platform decisions](architecture.md) |
| §13, build and verification | [Deployment](deployment.md), [operations](operations.md), CI validation and the two test profiles |
| §15, demo | [Runbook](demo/runbook.md), [pitch slides](demo/slides.md), [local evidence](../eval/results/) |
| §16–20, product | [Pricing, go-to-market, assumptions and partner readiness](product.md) |
| §22, judge questions | [Judge Q&A](demo/judge-qa.md) |

The proposal’s latency, accuracy, approval, satisfaction and price numbers are goals or hypotheses until measured in the stated environment. Replicate each command against the intended deployment before making a pilot claim.


## Acceptance follow-up

The [29 November fixture acceptance](../eval/results/acceptance-2026-11-29/README.md) records the preserved baseline, case-level failure categories, mode and tier changes, reviewed-view execution coverage, independently sealed glossary transfer and rollback of a wrong aggregate. It passed 80 service tests and nine running-stack tests. The 32-question benchmark reached 75% in automatic mode and 3/8 on joins. Azure and external deployment checks remain pending under the [deployment prerequisites](deployment.md#remaining-verification).


## Query-quality acceptance

The [latest fixture review](../eval/results/query-quality-2026-11-29/README.md) reached 32/32 overall and 8/8 joins in every mode on the unchanged sealed suite. The independent alternate oracle passed 24/24 comparisons. View coverage, glossary transfer and automatic rollback passed against the running stack. Deployment remains subject to the [live prerequisites](deployment.md#remaining-verification).
