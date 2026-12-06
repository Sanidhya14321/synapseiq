# Operations

## Daily operations

- Check the backend at `GET /ready`, then check all three `GET /health` endpoints.
- Watch active catalog events and Curator notices in the workspace activity feed. Join them to Synapse pipeline activity and backend audit using event ID, source run ID and correlation ID.
- Inspect the catalog before investigating planner behavior. Missing or outdated discovery can indicate a stale snapshot or failed notifier delivery.
- Review proposed definitions and evidence counts before approving. The proposal history records the reviewer, previous version and publication/rollback IDs. A regression automatically restores the previous revision and runs the golden suite again.
- Configure reviewer access separately from the identity that submits a job. Review the cost, data scope, model version and action before granting approval.

## Retry recovery

Replay the request with the original actor, workspace, body, correlation ID and idempotency or decision ID. For a failed Curator deployment, inspect the proposal status before acting. A decision stopped during validation, publication, evaluation, or rollback resumes from the saved transition. The original decision owns the workspace publication lock until it reaches a terminal state.

If the backend has applied a refresh and returned an ambiguous network error, resend the same event ID and body. A duplicate event must preserve the original asset, workspace and source run. A conflicting replay is an operator incident.

For job submission, reuse the original request and approval ID. Query `get_job_status` for the stable job ID before asking a user to submit a new job.

```sh
az synapse pipeline-run show --workspace-name "$LIVE_SYNAPSE_NAME" --run-id "$RUN_ID"
az containerapp logs show --name "$BACKEND_APP" --resource-group "$AZURE_RESOURCE_GROUP" --tail 80
az containerapp logs show --name "$CURATOR_APP" --resource-group "$AZURE_RESOURCE_GROUP" --tail 80
```

The application logger should carry IDs rather than bearer tokens. Keep token files outside the project and out of support attachments. Retain audit according to tenant policy and validate Azure Monitor collection before pilot.

## Publication recovery and progress

The web workspace submits proposal approvals and rollbacks as background operations. The reviewer sees each step (validating, publishing, evaluating, rolling back) while the browser polls `GET /v1/operations/{id}`, whose queued response includes `progress` and, during a retry, `retrying`. The Curator worker retries rate-limited and unavailable dependencies with back-off. Synchronous callers that omit `background` keep the original response.

Each workspace allows one publication at a time. If one is interrupted, the same reviewer can click approve or roll back again to resume it with a new decision ID. A lock older than `CURATOR_LOCK_TTL_SECONDS` (default 900) can be taken over by another decision. Failed Curator and chat requests are logged with method, path, status and error code.

## Verified queries

Any workspace reader can save a successful single-statement SQL answer with **Save as verified query** (`POST /v1/examples`). This creates an `example` proposal, which works like glossary changes. On approval, Curator dry-runs the SQL as the evaluator through the read-only SQL guard. The proposal fails validation if the guard rejects it or it returns no rows. Published examples are returned with the glossary, but only to callers who can access every table the SQL reads. The fixture planner reuses an example whose question matches closely (token overlap of at least `SYNAPSEIQ_EXAMPLE_MATCH`, default 0.8). The Azure planner receives the closest matches as `verified_examples`. Reused SQL still runs as the asking user, so row scope, masking and the guard still apply. Roll back the proposal to retire an example.

## SQL guard hints

When the read-only SQL guard rejects a column or table, the error keeps its code and message and adds `details`: `hint`, `column` and `did_you_mean`. Suggestions come only from readable, non-PII columns of authorized sources, or from authorized table names, so an unknown column and a restricted column still look the same. The agent passes the hint back to the planner for one bounded correction attempt, and otherwise includes it in the answer. `ORDER BY` may name a select-list alias when the alias does not collide with a real column.

## Value profiles

At catalog refresh, readable text columns with at most 25 distinct values are profiled, and their values are published as `column_values` on query tools. This includes the MCP tool `_meta`. The catalog drops values for any column classified as PII or sensitive, even when discovery supplied them. Callers with row scopes receive no profiles for row-scoped datasets, because profiles span every scope. The fixture planner uses profiles for category and region filters on top of its built-in lists. The fixture adapter profiles its synthetic rows. The Azure adapter does not yet emit profiles, so the catalog accepts `values` from discovery once a profiling step is added there.

## Recommended questions

`GET /v1/chat/{workspace}/recommendations` (and the web workspace's Ask view) suggests up to four starter questions per caller. Reviewed verified queries come first, followed by one "Count … by …" question per accessible query tool, built from its profiled columns. Each candidate is dry-planned: nothing executes, and candidates the planner would answer with a clarification are dropped. Results are cached for 10 minutes per caller, tool set and published examples. With the Azure planner, each dry plan is one model call, at most eight per cache miss. Labels are HTML-escaped because verified-query text comes from users.

## Result export and follow-ups

Tabular answers have an **Export CSV** action. The browser builds the file from the rows the caller already received, so no extra query runs and row scoping still applies. Cells starting with `=`, `+`, `-`, `@`, tab or carriage return get a leading `'`, so spreadsheets don't evaluate them as formulas. Negative numbers are left as they are. After the latest successful answer, the Ask view offers up to three **Ask next** chips. They come from the same planner-checked recommendations as the starter questions and leave out questions already asked in the conversation.

## SQL explanations and pinned answers

Successful SQL answers include `sql_explanation`, one sentence per executed statement. It is built from the sqlglot syntax tree of the SQL the backend actually ran, with no model call, so it can't misdescribe the query. Unparseable SQL gets no explanation. **Pin** on an answer saves the question in this browser for the current user and workspace (up to 8). The Overview lists pins, and running one asks the question again. Results are never cached, so access changes take effect on the next run.

## Scheduled reports, alerts and scan limits

**Schedule** on a successful read answer stores the executed tool call. The server takes it from the requester's journal, never from the browser. Every `CURATOR_REPORT_SECONDS`, the Curator calls `subscriptions/run-due` in each workspace where it holds the curator role. The backend runs each due report as its owner. Results, the five-row preview and the last 10 alert triggers are stored on the subscription and shown on the Overview. A report whose owner lost access becomes `suspended` and isn't retried. Delete it and re-create it after access is restored. In Azure, user-owned reports fail closed (`delegation_unavailable`) until a delegated refresh mechanism is configured, so scheduled reports are verified in fixture mode only.

`scan_too_large` means the plan estimate exceeded the workspace `max_scan_rows`. The answer includes the hint, and the planner retries once with it. Raise the ceiling in the workspace manifest only after checking the query plan.

## Evaluation and regression

Curator publication evaluations are targeted by default. Baseline, candidate and restored runs use the same cases: those whose reference reads the proposal's source table, business-vocabulary cases for glossary changes, and one sanity case per tier. Each evaluation records `scope` and `suite_cases`. Set `CURATOR_EVAL_SCOPE=full` to evaluate the whole suite, and run `eval.run_eval` for the full benchmark. `EVAL_RATE_LIMIT_RETRIES` (default 2) controls how many per-minute rate-limit windows an evaluation waits through.


The 32-question retail suite spans single-table, join, business vocabulary and model inference. SQL cases compare projected values as a multiset with a numeric tolerance. Model cases compare against direct scoring of the same version and signature. Each mode uses the same authorized actor and starts a separate chat thread. Curator signals in `curator/fixtures/signals.json` are independent of the held-out golden questions.

Run `python -m eval.run_eval --policy --output .synapseiq/evaluation.json` in the Curator environment against the intended profile. The report records mode-level accuracy, median elapsed time, authorization results and per-case IDs. Curator compares automatic mode for rollback and also tracks typed mode at baseline and candidate. Dependency outages invalidate the measurement and allow the same decision to resume. The report times the first correct answer using the changed tool and the first newly correct held-out business case. A reader attaching new golden data should regenerate SQL reference results explicitly and review the change. Keep questions opted out of Curator. For production, set the exact suite path per deployed evaluation scope. The bundled retail ground truth requires the bundled version of retail data.


For a reviewed view, the candidate receipt must show direct tool use or source provenance from the changed artifact. The Curator restores the previous revision if the artifact is unexercised, the candidate fails the existing automatic-mode guard, or a covered formerly correct case becomes wrong. The proposal marks missing artifact coverage as unverified. Candidate and baseline carry the same suite digest. Restore the original suite file before resuming an interrupted in-flight comparison whose suite changed.

Use `make fixture-acceptance STATE=.synapseiq/fresh-evidence` for full local verification. The standard Curator, metadata and vocabulary exercises each start with fresh synthetic state. This preserves the backend's evaluation quota during back-to-back benchmark runs. The runner reserves its evidence directory before checks begin. A failed run retains that directory and any receipts already written. For a retry, choose a fresh path.

The full runner also evaluates independent analytics phrasings. Those tests derive expected rows from the underlying synthetic orders, customers and returns, and check the order of the ranked projection. Their separate receipt is `alternate-evidence.json`. The main sealed benchmark and its scorer are unchanged.
