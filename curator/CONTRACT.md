# Curator HTTP API

Launch from repository root with `uvicorn curator.app:app --port 8001`.
Every workspace read/action carries the caller's backend-issued bearer. The API asks the governed backend for the caller's workspace access. In an Azure schedule, the authorized Synapse managed identity sends its Entra bearer to the run endpoint instead. Propagate `X-Correlation-ID` and retain the same request ID across retries.

| Method | Route | Request / response |
|---|---|---|
| GET | /health | Curator process health |
| GET | /v1/proposals?workspace_id=… | `{records:[{id,version,data,…}]}` |
| GET | /v1/evaluations?workspace_id=… | Same envelope, measured runs and per-case results |
| GET | /v1/activity?workspace_id=… | Same envelope, notices for this workspace |
| POST | /v1/runs | `{workspace_id,run_id,correlation_id}` → `{run_id,proposal_ids}` |
| POST | /v1/proposals/{proposal_id}/decisions | `{workspace_id,decision_id,action,correlation_id}`; action approve, reject or rollback |
| POST | /v1/packs/{name}/proposals | `{workspace_id,run_id,correlation_id}`, proposals from a versioned bundled pack |

Decision responses are shared proposal records. Reviewers may resume an interrupted decision with the same ID. A workspace with an interrupted publication blocks later publications until the original decision is resumed. Activity and evaluation records are scoped to the caller's workspace. Proposals intentionally omit raw user questions and corrections. A regression immediately starts the rollback of the candidate revision.

Stable UUIDs are derived from workspace, original run and proposal or decision identities. External DDL only proceeds with a recorded approval. The baseline and candidate run the same sealed suite with the same evaluator. Matches use execution results and numeric tolerance. A rollback result is also evaluated and recorded.

`POST /v1/schedule` accepts the run body plus `workflow: "digest" | "anomaly"`. It records the outcome and publishes workspace-scoped activity. Fixture mode evaluates a synthetic return-rate rule. Azure rules are operator-provided through `AUTOMATION_RULES_FILE` and may use only governed typed queries. Alert delivery is by workspace activity and the connected UI. The scheduler itself sends no outbound messages.

Azure clustering calls Agent 1's `/api/curator_clusters` with stable signal IDs and vectors derived from opted-in telemetry. Raw questions and feedback do not enter the Spark job parameters. The service records a run outcome after Spark and proposal persistence succeed.

In Azure mode a new run or reviewer publish/rollback request returns HTTP 202, a durable `operation_id` and a same-service `Location`. Poll `GET /v1/operations/{id}?workspace_id=…` with the original authorized bearer. Persisted leases allow a worker to recover interrupted processing, and the original submission can be replayed after a transient failure. A completed operation returns the original run or decision response. An Azure user must have a verified delegated identity and reviewer/approver role for decisions. The fixture mode executes synchronously so tests can assert immediately after each step.


View proposals expose `artifact_verification` after candidate evaluation. A candidate with zero held-out execution coverage reverts to the previous revision with `rollback_reason=evaluation_no_artifact_coverage` and `artifact_verification=unverified`. Covered numerical regressions use `evaluation_regression`. Evaluation receipts include the sealed suite SHA-256 digest and per-case artifact coverage. Observed fixture rows may be captured by the standalone evaluator and are excluded from shared Curator evaluation records.
