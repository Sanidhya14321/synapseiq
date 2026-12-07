# Analyst experience contract

Run `python -m ui.serve` from the repository root. The default port is 8002, and the Chainlit UI is at `/chat/`. Build `ui/Dockerfile` with the repository root context.

All chat HTTP routes require the caller's delegated bearer token. The service resolves the authenticated actor and authorized workspace through Agent 2. A workspace segment can be the returned `route_id`. For Azure resource IDs use the supported route alias or the returned encoded route ID. Workspaces, threads, and question IDs are isolated by the authenticated actor. The same `request_id` and payload returns the existing result. Use a new ID for a new question.

| Method and route | Body or behavior |
|---|---|
| GET /health | Process and local state wiring |
| GET /v1/chat/workspaces | Authorized workspace IDs and actor |
| POST /v1/chat/{workspace}/ask | `{thread_id, question, request_id, mode?: "auto"\|"typed"\|"sql", curator_opt_in?: false}` |
| GET /v1/chat/{workspace}/pending?thread_id=... | Pending approvals for the thread |
| POST /v1/chat/{workspace}/approvals/{id} | `{thread_id, decision: "approved"\|"declined"\|"resume"}`. Resume uses the backend-approved decision already on record. |
| POST /v1/chat/{workspace}/feedback | `{thread_id, question_id, rating: -1\|0\|1, correction?}` |
| GET /v1/chat/{workspace}/activity?after=0 | Governed catalog activity, curated activity, and pending changes |
| GET /v1/chat/{workspace}/admin/{proposals\|evaluations} | Curator review data with caller authorization |
| POST /v1/chat/{workspace}/admin/runs | `{run_id,correlation_id}`. Queued operations include `operation_id`. |
| GET /v1/chat/{workspace}/admin/operations/{id} | Read queued operation status or the eventual Curator result. |
| POST /v1/chat/{workspace}/admin/proposals/{id}/decisions | `{decision_id,action,correlation_id}`, action approve, reject, or rollback |
| GET /v1/chat/{workspace}/reports/{question_id}?thread_id=... | Download the caller's Power BI project ZIP |

Ask returns `{status,question_id,correlation_id,thread_id,workspace_id,answer,tool,result,approval,attempts,latency_ms}`. A successful SQL answer also carries `sql_explanation`, one deterministic plain-English sentence per executed statement (`agent/sql_explain.py`). It may also carry `definitions_used: [{id,term,version,definition,object_name}]`, the active reviewed glossary records the question invoked, pinned to their record version. For a single read tool it carries `plan: {tool,arguments}`, which the web `POST /workspace/api/{ws}/subscriptions` (`{thread_id,question_id,frequency,alert?}`) schedules as a report. The server reads the plan from the caller's own conversation journal and never accepts client-supplied tool calls. States include `success`, `empty`, `clarification`, `denied`, `error`, `approval_required`, and `declined`. A failed turn may carry a machine-readable `failure_code`; operational examples include `mcp_unavailable`, `source_unavailable`, `planner_unavailable`, and `rate_limited`. Tool data under `result` includes rows, SQL, lineage, freshness, and stable source IDs when returned by the backend. An HTTP success with `approval_required` is a paused graph. A backend approver can decide separately, then the requester can resume the paused conversation under their own token.

This service uses Agent 2's Streamable HTTP MCP for discovery and execution, and REST for telemetry, events, and approval decisions. It fetches a fresh catalog per question. Connected browsers open an MCP tools/list_changed listener and poll scoped activity as a fallback. Stable request/proposal identifiers propagate to the related service; raw access tokens never enter the graph state or persistent journal. The default checkpoint is SQLite and requires a persistent volume with a single active server replica. The deterministic planner is enabled only via explicit local mode. In live mode the planner uses Azure OpenAI and sends question text, authorized tool schemas, and authorized glossary metadata. Query result rows remain out of the LLM context.


The [experience handoff](../ui/README.md) gives demo, startup, and verification commands. [Channel configuration](../integrations/CONTRACT.md) describes optional service endpoints and live prerequisites.

## Analytics metadata and verification

The planner reads qualified source names, stable dataset IDs, public column
schemas, row grain and reviewed view metadata from the actor-scoped MCP
catalog. Order and return facts use the existing typed query contract described
in [governed retail relationships](../backend/RETAIL_RELATIONSHIPS.md). The
deterministic fixture planner uses SQL only when enabled and when the required
relationships and keys are present in the discovered catalog. Relationship
selection stays subject to backend execution and scoped access.

The active workspace glossary can define a named measure over a source and
a supported aggregate. Missing or competing definitions and unsupported
row grains prompt clarification. Reviewed views can satisfy a compatible
aggregation when their approved base source, metric alias and complete grouping
match and the request has usable filters at that grain. Evaluation checks the
view's actual values against its separate reference execution.

Runtime checks compare result identity, provenance, projection, row count and
group grain with the call. Period responses preserve their source information
per period. These checks assure the result shape and traceability. Semantic
equivalence and aggregate values are measured by the independent evaluation.

The Azure planner follows the same catalog contract. The locally tested Azure
SDK path uses a synthetic HTTP response and validates the catalog that reaches
the model and the resulting plan. Real model behavior requires Azure access.

Ranking and event-grain rules are exercised in
[experience analytics tests](../tests/experience/test_analytics.py).
Use the discovered `order_by` and `limit` capabilities for a ranked typed
projection. Use the authorized SQL fallback when sorting needs a readable
field outside the requested projection. Return-event counts count event rows.
A distinct returned-order count only uses a typed `count_distinct`
alternative advertised for that column, with governed SQL available where
authorized. Order-cohort counts use the order date and returned flag, while
return-event measures use the return date unless an order-date basis is
explicitly requested.

## Clarification choices

A `clarification` turn may carry `choices`: up to four rephrased questions built from the caller's typed tool schemas. Each choice is dry-planned with the same planner before it is returned, so it can be answered under the caller's current access. Clients offer them as one-click follow-ups.
