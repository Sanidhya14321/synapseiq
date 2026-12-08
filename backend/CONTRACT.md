# SynapseIQ governed backend

Agent 2 owns the REST and MCP service, the execution boundary, and shared records. The service listens on port 8000. Build `backend/Dockerfile` from the repository root. Use Python 3.12 and install `backend/requirements.txt` for source runs. The root launcher configures all three application services for the synthetic fixture profile.

## Run and verify

```sh
make setup
.venv/backend/bin/python -m pytest -q tests/backend
backend/run-postgres-tests.sh
```

The Postgres command requires `initdb` and `pg_ctl` and starts an isolated loopback test cluster. Both commands exercise the same service contracts. `tests/backend/test_warehouse.py` checks the PostgreSQL warehouse adapter against the in-memory adapter when `SYNAPSEIQ_TEST_WAREHOUSE` points at a server (CI runs it against Postgres 17).

To start just the fixture backend from the repository root, load the root launcher's synthetic identities, set `SYNAPSEIQ_PROFILE=fixture`, then run `.venv/backend/bin/python -m uvicorn mcp_server.app:app --port 8000 --no-access-log`. For local state under `.synapseiq/`, create the directory and set `SYNAPSEIQ_DATABASE_URL=sqlite:///.synapseiq/backend.sqlite3` before starting the service. To switch catalog fixtures during a run, set `SYNAPSEIQ_FIXTURE_CATALOG` to a JSON file before startup and replace that file atomically when updating the data. `SYNAPSEIQ_POLL_SECONDS` defaults to 300 and can be set to 1 for a fixture demonstration.

## Identity and configuration

| Setting | Purpose |
| --- | --- |
| `SYNAPSEIQ_PROFILE` | `fixture` or `azure` (Microsoft Entra ID bearer validation; requires `SYNAPSEIQ_WAREHOUSE_URL`). Fixture bearer tokens are usable only in fixture mode. |
| `SYNAPSEIQ_WAREHOUSE_URL` | PostgreSQL warehouse (read-only role). Unset: in-memory catalog rows. `SYNAPSEIQ_WAREHOUSE_SCHEMAS` (`curated,landing_views`), `SYNAPSEIQ_WAREHOUSE_TIMEOUT_MS` (30000). |
| `SYNAPSEIQ_DATABASE_URL` | SQLite file for fixtures or `postgresql+psycopg://…` in production. Use TLS and a secret reference. |
| `SYNAPSEIQ_WORKSPACES_FILE` or `SYNAPSEIQ_WORKSPACES_JSON` | One manifest entry per workspace ID. Set the SQL database and SQL host or one `sql_targets` item, Function base URL and audience, classification, operation parameter schemas, and cost estimates. |
| `SYNAPSEIQ_GRANTS_JSON` | Actor object ID to user flag and workspace-grant map. Each workspace grant lists roles and can restrict `datasets`, `models`, and `row_scopes`. An empty allowlist grants no assets of that kind. |
| `SYNAPSEIQ_FIXTURE_TOKENS_JSON` | Synthetic credential-to-actor map for fixtures. |
| `SYNAPSEIQ_ENTRA_TENANT`, `SYNAPSEIQ_ENTRA_AUDIENCE`, `SYNAPSEIQ_ENTRA_USER_SCOPE` | Backend API tenant, expected token audience, and delegated scope. The scope defaults to `access_as_user`. The API validates Entra v2 bearer signature, issuer, expiry, tenant, audience, user scope or application role, and explicit actor grants. |
| `SYNAPSEIQ_OBO_CLIENT_ID`, `SYNAPSEIQ_OBO_CLIENT_SECRET` | Secret-backed app credential for delegated SQL. Configure the SQL API delegation and provision the user's Synapse database roles. |
| `SYNAPSEIQ_MANAGED_IDENTITY_CLIENT_ID` | Optional client ID for a user-assigned backend identity. It needs catalog visibility, Agent 1's execution scope and, if configured, access to the model manifest. This identity can be limited to metadata visibility in SQL. |
| `SYNAPSEIQ_SQL_WORKLOAD_MI_CLIENT_ID` | Optional separate user-assigned SQL workload identity. Grant narrowly scoped SQL SELECT permissions and list the approved incoming service actor OIDs under `sql_workload_actors` in each workspace. |
| `SYNAPSEIQ_EVENT_HMAC_JSON` | Optional workspace-to-secret map for signed catalog deliveries. Entra bearer is the default Azure integration. |
| `SYNAPSEIQ_MIGRATE` | Defaults to `1`. Set to `0` to run with a separate runtime database identity after migrating. |

Each grant is shaped like `{"user":true,"workspaces":{"retail":{"roles":["reader","sql"],"row_scopes":{"region":"South"}}}}`. Roles are `reader`, `sql`, `operator`, `approver`, `notifier`, `curator`, `evaluator`, and `auditor`. Tool access requires `reader`, `operator`, `curator` or `evaluator`. Free-form SELECT additionally requires `sql` or `evaluator`. `evaluator` has higher bounded rates for the sealed test suite. Fixture discovery and MCP session setup share a quota of 4,000 requests per minute, with up to 2,000 per entry point. Azure evaluator discovery remains at 1,000 total and 500 per entry point. The execution quotas are independent. Use a separate user object ID with that grant. An `approver` must be a delegated user. Assign only the roles appropriate to the actor. The configured `row_scopes` values for Function workloads must agree with the user's database authorization. A row-scoped user sees a dataset only when the manifest maps a scope column or declares the dataset public.

Run `python -m storage.migrate` with the migrator URL before disabling in-app migrations. The production runtime role needs schema usage, sequence usage, SELECT and INSERT on `app_records`, SELECT/INSERT/UPDATE on `catalog_snapshots` and `action_claims`, and SELECT/INSERT/UPDATE/DELETE on `rate_limits`. This keeps audit and record versions append-only to the runtime role. Application storage and Synapse query connections use separate identities and connection settings.

The fixture manifest [`mcp_server/fixtures/workspaces.json`](../mcp_server/fixtures/workspaces.json) shows every field. Agent 1's generator produces the deployment-specific version.

## HTTP and MCP

Every route except `/health` and `/ready` requires `Authorization: Bearer <token>` or, on `/admin/refresh`, an authenticated notification signature. Use the `route_id` from workspace discovery in REST paths. A full Azure workspace ID contains slashes and is represented as `~` followed by unpadded URL-safe base64 in a workspace route. MCP accepts the canonical ID or this alias in `X-Workspace-ID`. Use `X-Correlation-ID` to join logs and `Idempotency-Key` for the stable identity of a submitted action. Request, correlation, event and source-run IDs are opaque, case-sensitive, and at most 128 characters. Canonical Azure asset IDs remain workspace-qualified.

| Route | Input and response |
| --- | --- |
| GET /health | `{status,profile}` |
| GET /ready | HTTP 200 for a fresh catalog in every configured workspace, otherwise 503 |
| GET /v1/workspaces | `{actor,user,workspaces:[{id,route_id,roles}]}` |
| GET /v1/workspaces/{workspace}/tools | `{workspace_id,revision,tools:[{name,description,inputSchema,…}]}` |
| POST /v1/workspaces/{workspace}/tools/{name} | `{arguments:{…},approval_id?:string}` |
| GET, POST, DELETE /mcp | Stateful Streamable HTTP. Send the bearer and `X-Workspace-ID` for initialization and all subsequent requests. |
| POST /admin/refresh | Authenticated event from the Synapse Notifier or Curator |
| GET /v1/workspaces/{workspace}/events | `{events,next_after}`. Supports sequence `after`, ISO `since`, and `limit`. |
| POST /v1/workspaces/{workspace}/approvals/{id} | `{"decision":"approved"}` or `{"decision":"declined"}` |
| GET /v1/workspaces/{workspace}/approvals/{id} | Requester or workspace approver |
| GET, POST /v1/workspaces/{workspace}/records/{kind} | GET returns `{records,next_after}` and supports `limit`, `after`, `since`, `status`, and exact `id`. POST takes `{id,data,expected_version?}`. Exact ID lookup returns the latest visible version. |
| GET /v1/workspaces/{workspace}/glossary | Latest active, scoped entries, each with `id` and record `version` |
| GET, POST /v1/workspaces/{workspace}/subscriptions | Caller's scheduled reports. POST `{question,tool,arguments,frequency:"hourly"\|"daily"\|"weekly",alert?:{column,op:"gte"\|"lte"\|"gt"\|"lt",threshold}}` for a user principal and a read tool (`query_*` or `run_readonly_sql`, else 422 `subscription_requires_read`). The first run happens immediately as the caller. Up to 20 per owner. |
| DELETE /v1/workspaces/{workspace}/subscriptions/{id} | Owner only; otherwise 404 |
| POST /v1/workspaces/{workspace}/subscriptions/run-due | Non-user `curator` identity only (the Curator scheduler). Runs each due report as its owner via `Auth.principal_for`, using the owner's current roles, allowlists and row scope. A revoked grant marks the report `suspended`. Azure user reads fail closed with `delegation_unavailable` because no delegated assertion is stored. `?force=true` works only in fixture mode. Returns `{due,ran,triggered,suspended,errors}`. |

The official Python MCP SDK serves request-scoped tool discovery and sends `notifications/tools/list_changed` to connected sessions after their authorized catalog revision changes. Tools are generated at listing and re-resolved at execution. Each MCP session is bound to one actor and workspace. Keep a single active backend replica for stateful MCP, or use ingress affinity. Clients reconnect and list again if a session expires or the service restarts. REST callers can use the scoped revision to invalidate their own cache.

Tool results include `untrusted_content: true`. Catalog descriptions are separate untrusted metadata. `catalog_checked_at` is the last successful scan, while source `freshness` comes from an observed source event and can be null. SQL object modification time is separately recorded when available.

Self-serve accounts (when `SYNAPSEIQ_SIGNUP_WORKSPACES` is set): `GET /v1/accounts/config`, `POST /v1/accounts/signup {email, password, name}`, `POST /v1/accounts/login {email, password}` (returns a `siq_ses_` session bearer once) and `POST /v1/accounts/logout`. These routes are public; sign-up and login are rate-limited and login errors don't reveal whether an account exists. Account grants are stored in the application store and resolved after static grants. The first account per workspace is elected owner inside one transaction.

Data sources and members: `POST /v1/sources {name, url, schemas}` connects a PostgreSQL database for a signed-in person (not a token). It returns `{workspace, name, database (masked), tables, pii, writable}`. `GET /v1/sources` lists the caller's connected databases; `DELETE /v1/sources/{workspace}` (owner) disconnects one. `GET/POST /v1/workspaces/{ws}/members {email, role: analyst|owner}` and `DELETE …/members/{id}` need the `reviewer` role. `/v1/workspaces` entries may carry a display `label`. Connection URLs are encrypted at rest and never returned.

Synapse servers and access: `GET /v1/workspaces/{ws}/synapse-server` returns `{workspace, server}` where `server` is `null` or `{status: building|ready|failed|unavailable, tools, path, command, seconds, builds, added, removed, rebuild, error?}`; `POST` (owner, 6 per minute) rebuilds with `--discover` and refreshes the catalog. `GET /v1/workspaces/{ws}/access` returns the caller's `{roles, row_scope, datasets, withheld_personal_columns, limits, needs_approval, summary}`. `GET /v1/workspaces/{ws}/access-requests` lists requests (owners see all, others their own); `POST … {table, column, reason}` asks to release one withheld column of a connected database (`404 not_withheld`, `409 always_withheld|not_connected`, `422 reason_required`); `POST …/{id} {decision: approved|declined}` (owner, not the requester: `403 separation_of_duties`; `409 already_decided`). A request without `column` asks to share a whole table listed by `GET /v1/workspaces/{ws}/unlockable` (`404 not_unlockable`); an owner's own table request is approved immediately and the table is added to the source's `extra_tables`. Saved tools: `GET/POST /v1/workspaces/{ws}/saved-tools {name, question, tool, arguments}` (POST owners, read tools only, connected databases), `DELETE …/saved-tools/{slug}`, and `GET /v1/workspaces/{ws}/saved/{slug}` runs one under the caller's access. `GET /v1/sources` entries add `synapse_activity` and `saved_tools`.

Personal access tokens: `POST /v1/tokens {name, days 1-90}` (a person's own bearer only; returns `token` once), `GET /v1/tokens` (the caller's tokens, never the secret) and `DELETE /v1/tokens/{id}` (revoke). A `siq_pat_…` bearer authenticates as its owner with the owner's current grants, restricted to the `analyst`, `reader` and `sql` roles. It expires, stops working when revoked or when the owner's access is removed, and cannot manage tokens. Only the SHA-256 digest is stored.

Query and SQL results also carry `policy: {row_scope, withheld_columns, row_limit, limit_reached}`: the row filter applied to this caller (for example `{"region":"South"}`, or `{}` for full access), the PII columns of the source datasets that were withheld, and the row cap. Clients show it so that a scoped total is never read as a workspace total. Query and SQL results carry `estimate: {cost_usd, rows_scanned, full_scans}`. Before execution, the adapter estimates rows touched from the query plan (SQLite `EXPLAIN QUERY PLAN` in memory, PostgreSQL `EXPLAIN (FORMAT JSON)` in the warehouse): full scans and range searches inside a join multiply, equality index lookups and hash/merge joins add. A workspace `max_scan_rows` ceiling rejects larger plans with 422 `scan_too_large`, with `details: {rows_scanned, max_scan_rows, full_scans, hint}`. The agent replans once with the hint. The configured USD scan bounds (`scan_estimates_usd`, `max_query_cost_usd`, `approval_above_sql_usd`) apply in addition.

### Tool shapes

- `describe_<dataset>` accepts an empty object, returning approved column types and descriptions, source freshness and lineage.
- `query_<dataset>` accepts optional `columns`, `filters`, `group_by`, `metrics`, `order_by` and `limit`. For example, a filter is `{"column":"region","op":"eq","value":"South"}` and a metric is `{"op":"sum","column":"order_amount","alias":"total_amount"}`. Filter values and row-scope values are bound parameters. The generated schema enumerates usable columns and operators per type. `limit` is bounded by 1,000 and result rows are bounded by a configurable serialized size.
- `count_distinct` is a typed metric with exactly one readable `column`. For example, `{"op":"count_distinct","column":"order_id","alias":"returned_orders"}` counts unique non-null order IDs after applying row scope and filters. The default alias is `count_distinct_<column>`. Use the existing alias collision, grouping, ordering, limit, and query budget rules. The generated SQL uses Synapse's bigint aggregation. [COUNT_BIG in Synapse SQL](https://learn.microsoft.com/en-us/sql/t-sql/functions/count-big-transact-sql?view=azure-sqldw-latest)
- `run_readonly_sql` accepts `{"sql":"SELECT COUNT(order_id) AS n FROM curated.orders"}`. The separate T-SQL policy authorizes source tables and columns, covers bounded single SELECTs with explicit joins and standard aggregates, and adds or enforces TOP. More complex shapes require a reviewed Synapse view. The structured tool applies application row scope for row-scoped data. The fallback is unavailable on those datasets to a scoped actor.
- `predict_<model>` accepts signature-bound inline `rows` or an approved `table_ref`. Inline rows are limited to 100. Table references enter the approved batch path. `check_drift_<model>` accepts an approved `table_ref`.
- `submit_spark_job`, `run_pipeline`, `author_pipeline` and `write_back` accept `{operation,parameters}` matching a workspace-registered operation. Authoring uses a daily refresh template with a bounded UTC schedule. A separate approval authorizes each validate, publish or enable action. Enabling requires an already published matching template and schedule. Write-back is restricted to the order-review decision workflow. `get_job_status` accepts a backend `job_id`. Agent 1 supplies the source run ID and publication outcome. Dynamic scoring output is listed only to the job owner while their execution scope still matches.

### Approval and retry semantics

An action needing approval returns HTTP 409 with `{error:{code:"approval_required",message,details:{approval_id,action,estimate,expires_at,…}},correlation_id}`. This is also MCP structured error content. The estimate includes unsigned USD and duration fields. The service binds the approval to the precise workspace, requester, action, arguments, source objects, execution policy and estimate. Approvers decide via the decision endpoint. The original actor resubmits the original tool arguments with that `approval_id` in the REST envelope or MCP arguments. The same request ID and matching arguments preserve the action identity. Expiry is a Unix UTC timestamp. An approval is a one-time execution permission. Replaying job submission with the same approval returns the same backend job ID. An expensive synchronous query cannot be repeated using its consumed approval, and raw rows are never stored as an approval result.

Function jobs, template publications and writes carry the same operation UUID on retry. The approved request, claim, locks, recorded approver and outcome are persisted. A direct Synapse pipeline uses `createRun`, which lacks a caller-supplied run ID. The adapter reconciles an ambiguous request by its configured idempotency parameter, `job_id` by default and avoids replaying a possibly accepted POST. Only register a direct pipeline that explicitly supports the configured input and correlation and actor parameters. Identifier mismatch, completed approval conflict and stale catalog have distinct error codes. A declined action is denied. A changed or expired approved plan requires a new approval. Errors use `{error:{code,message,details},correlation_id}`.

## Catalog integration and application records

A synthetic minimal catalog event is [catalog_event.json](../mcp_server/fixtures/catalog_event.json). Send an Entra service token with the workspace `notifier` role or send `X-SynapseIQ-Timestamp` in Unix seconds and `X-SynapseIQ-Signature` as the lowercase hex HMAC-SHA256 of `timestamp + "." + raw_body`. The endpoint requires the same ID on retried deliveries and rejects conflicting reuse. Notifications are hints. Every refresh re-reads the warehouse tables and catalog metadata. Polling follows the same path and detects removal and schema changes. The full snapshot is published atomically. Failed scans preserve the previous snapshot and discovery fails closed when that snapshot expires.

Agent 3 forwards the caller's token and records interaction telemetry through the shared endpoint. Questions and feedback are actor-owned. `curator_opt_in` allows redacted text to reach the Curator. Optional `share_with_curator` on feedback can narrow consent inherited from the question. Private question text, private corrections, and raw SQL are omitted from shared persistence. Audit keeps generated parameterized SQL templates or a free-form SQL fingerprint. Curator service identities use `proposals`, `evaluations`, `semantic`, `glossary`, `automations` and `activity`. Versioned records use `expected_version` for compare-and-swap. Curator state transitions remain owned by Agent 4. `jobs` and `audit` are service-managed and scoped on reads.

Least privilege is a read-only warehouse role plus backend policy (roles, row scope, PII, scan ceiling, approvals). Fixture execution uses in-memory data with T-SQL transpilation and simulated model/job results; fixture drift values are precomputed synthetic examples. Model scoring and Spark-style jobs are stubs in both local modes.

Platform references. [MCP tool discovery and change notifications](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [PostgreSQL EXPLAIN](https://www.postgresql.org/docs/current/sql-explain.html)

## Follow-up contracts

[Governed retail relationship queries](RETAIL_RELATIONSHIPS.md) documents the order and return grains, discovery fields, source policy and fixture verification. Shared record writes validate declared identifier fields separately from free text so proposal decisions, evaluation references and retry keys survive a round trip even when a UUID has an all-numeric suffix. The same validation preserves frozen observation IDs and candidate evidence IDs when Curator resumes a saved run. Older fixture state that persisted redacted IDs requires a fresh synthetic run.
