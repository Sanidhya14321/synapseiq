# SynapseIQ Azure service contract

## Catalog and data

A workspace ID is the lowercase Azure resource ID. Dataset IDs are
`<workspace_id>/datasets/<database>/<schema>/<name>`; the model ID is
`<workspace_id>/models/return_risk`. A training job UUID is the immutable
model version. The Azure pipeline run ID is the source run ID. Services
supply the original actor and correlation ID from their authorization context.

The Function sends JSON matching [catalog event schema](fixtures/catalog-event.schema.json)
to Agent 2 at `POST /admin/refresh` with an Entra application bearer token,
`Idempotency-Key` and `X-Correlation-ID`. The first accepted payload, timestamp
and event ID are reused across deliveries. A 2xx acknowledges the event.
Network errors, 408, 429 and 5xx leave it pending. Other non-2xx responses
move it to operator review. Agent 2 must commit the receipt and refresh
or mark the refresh durable before acknowledging. [Delivery outcomes](fixtures/notification-outcomes.json) describe accepted, retryable and rejected examples. The event is a hint and discovery checks live SQL or the authenticated model manifest.

Examples are [pipeline publication](fixtures/event_returns_nov.json),
[raw-file publication](fixtures/event_vendor_feed.json), and
[model registration](fixtures/event_return_risk.json). A SQL disappearance
is represented by `dataset.removed`. A drift alert is `model.drift` with
the model version and per-feature PSI in `asset.drift`.

| Object | Definition and lineage |
| --- | --- |
| `curated.orders` | One accepted order per ID. `order_amount` is the pre-refund amount. Source `retail/seed/v1/orders.parquet`. |
| `curated.returns` | One accepted return per return ID, associated to an order. Source `retail/seed/v1/returns.parquet`. |
| `curated.customers` | Synthetic customer profile with region; email and phone are classified and masked. Source `retail/seed/v1/customers.parquet`. |
| `curated.regions` | Region lookup and country. The `region` column is an alias of `region_name` for policy. |
| `curated.orders_nov` | Orders placed in November 2026. |
| `curated.returns_nov` | Returns associated with those November orders, including a refund posted in December. Absent until `pl_ingest_returns` succeeds. `pl_remove_returns` drops the view and emits the removal event. |
| `curated.order_facts` | One row per order including orders without returns. Per-order refunds and event counts are aggregated by order ID and region before joining. Includes category, customer segment, and country. |
| `curated.return_facts` | One row per return event with the matching order category, segment and country. Use `return_date` for event-period filters. The projection has refund amounts and no gross order amount. |
| `curated.model_training` | September and October labeled orders. Training uses September and validates on October. Retraining uses September and October with November as holdout. |
| `curated.vendor_*` | Versioned snapshot of a completed landing Parquet blob, limited to `vendor_id` (BIGINT), `region` (VARCHAR), and `units` (BIGINT). The ingest identity pins the ETag. |
| `curated.order_reviews` | Lake-backed, append-only decisions for an allowed order and region. |
| `copilot_outputs.return_risk_<job UUID without hyphens>` | Spark scores projected through a region-filtered result view. |

[Retail aggregates](fixtures/retail-aggregates.json) give the authoritative
1200-order generated sample totals by order month, category and region.
Return rate at that grain is orders with at least one return divided by
orders. `retail.json` is the separate small integration test fixture.
Azure freshness of event-driven objects is the emitted UTC `published_at`
and source run receipt. Bootstrap's immutable source revision is `seed/v1`;
SQL catalog modify times and polling cover later administrative changes.

Both pools install the same fact projections over their scoped inputs.
The seed enforces unique order IDs, customer IDs and region names, with
each return tied to an order in the same region. Use order facts for
counts, gross and net, and return facts for refund events, reasons, or
event dates. In the small grain regression, three orders gross 380 and
two orders have three return events totaling 45. Net is 335. The South
actor sees two orders grossing 180, with two return events totaling 25
and an order net of 155. The North actor sees one order grossing 200,
one return of 20, and net 180.

### Distinct counts

Order facts already guarantee one row per readable order. Use an order
count there, optionally filtered to `returned_flag = 1`, for an order
period. On return facts, use `COUNT(DISTINCT order_id)` for the number
of orders matching a reason or return-event period. Two matching returns
on one order contribute two events and one distinct order.
[Synapse COUNT syntax](https://learn.microsoft.com/sql/t-sql/functions/count-transact-sql)

Distinct buyers using order dimensions such as region, category or order
period can be counted on `curated.orders.customer_id` when the caller
already has access to that column. Both fact projections omit the customer
identifier. Distinct buyer counts combining customer segment, country,
refunds or return-event filters require their own reviewed aggregate and
grain. Adding grouped distinct counts only makes sense at the specific
requested grain, since summing distinct counts across overlapping groups
can count the same buyer twice.

The regional duplicate-return fixture has three matching return events
for two distinct orders. The South scope sees two matching return events
for one order and one buyer across its two orders. The North scope sees
one matching return event for one order and one buyer.

## Execution

All non-health Function routes require an application bearer token for
`NOTIFIER_AUDIENCE`. Agent 2 uses the configured catalog managed identity.
Its application policy authorizes actor, approval, region scope and cost
before it makes any Function call.

| Method and path | Request and behavior |
| --- | --- |
| POST `/api/jobs` | `{workspace_id,job_id,actor,correlation_id,operation,parameters}`. Reuse the canonical UUID across retries. |
| GET `/api/jobs/{job_id}` | `{job_id,workspace_id,state,source_run_id,actor,correlation_id,result,failure}`. Terminal states are `published`, `failed`, `cancelled`. A `submitting` receipt may be awaiting Synapse reconciliation. |
| GET `/api/models` | `{models:[{model_id,model_version,trained_at,signature,metrics,...}]}`, ordered by training time. Model versions remain addressable. |
| POST `/api/predict` | `{workspace_id,actor,correlation_id,model_id,model_version,rows:[{category,region,order_amount}]}`, 1–100 rows. Returns model and workspace IDs, correlation, and `predictions:[{return_probability}]`. |
| POST `/api/curator_clusters` | Curator identity. `{workspace_id,job_id,actor,correlation_id,items:[{id,embedding}]}`. One to 500 observations with fixed vector length. Pass opaque signal IDs and float embeddings. |
| GET `/api/curator_clusters/{job_id}` | Curator identity. On `published`, `result.clusters` contains groups of original signal IDs. |
| POST `/api/publications` | Curator identity. See [publication request](fixtures/publication.json). `validate` performs a bounded SQL read, `publish` creates the reviewed shape, and `rollback` uses `target_revision` with the current `expected_revision`. A null target removes the first version. Validation returns `{validated:true}`. Publication returns `{revision,event_id,event}`. |
| POST `/api/pipelines` | `{operation_id,workspace_id,actor,correlation_id,template:"daily_retail_refresh",hour_utc,minute_utc,action}` with action `validate`, `publish` or `enable`. The reviewed schedule defines a stable artifact name. Publish creates a disabled trigger and enable requires its own authorized action. |
| POST `/api/writeback` | `{operation_id,workspace_id,actor,correlation_id,dataset:"curated.order_reviews",order_id,region,decision}` with decision `reviewed`, `hold` or `release`. Order and region must match the authoritative order. Successful retries return the same outcome. |

| Job operation | Parameters |
| --- | --- |
| `train`, `retrain` | `{dataset:"curated.model_training"}`. Use a workspace-wide approval. |
| `batch_score`, `rescore`, `drift` | `{dataset,model_version,regions}`, where dataset is `curated.orders` or `curated.orders_nov`; regions are an explicit grant-derived list or `["*"]` for a workspace-wide grant. |
| `ingest_returns`, `remove_returns` | `{}`. Use a workspace-wide approval. |
| `curator_cluster` | Created at the dedicated Curator endpoint from ID/embedding pairs. |

An existing UUID and a changed request conflict. Spark receipts are stored
under `work/jobs/<job_id>/<source_run_id>/result.json`. An ambiguous
CreateRun response is reconciled by pipeline name and job parameter. If
an ambiguous submission remains unresolved, an operator checks Synapse
Monitor and the request receipt before authorizing another job ID. This
avoids issuing a second opaque submission. Scores are staged per attempt
and exposed through the approved SQL view after the receipt is finalized.

Publication and rollback to an existing revision include
`asset.reviewed_view` with `source`, `group_by`, and `metrics`.
The `metrics` values are approved input columns keyed by output alias.
Removal events omit the definition. The metadata carries no SQL.

## Query identity

Get a SQL token for `https://database.windows.net/.default` via Entra OBO
from the user's authenticated API access token. With ODBC Driver 18,
supply access-token attribute 1256 (UTF-16LE with a little-endian
byte-length prefix), enforce TLS with certificate validation, and disable
connection pooling across users. Direct readers use the region roles
created in SQL bootstrap. The catalog identity receives metadata
visibility. SQL grants and runtime guards both apply. Dedicated and
serverless SQL tests must pass under two distinct delegated identities
before a live access-control claim.

Refer to the [Azure runbook](../infra/README.md) for outputs, deployment,
verification and external prerequisites.
