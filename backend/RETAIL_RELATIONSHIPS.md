# Governed retail relationship queries

Retail relationships are exposed through two reviewed datasets using the existing typed query API. Request schemas stay actor-specific. Clients send the usual optional `columns`, `filters`, `metrics`, `group_by`, `order_by` and `limit` fields. The [backend contract](CONTRACT.md) defines the REST and MCP envelopes.

| Tool | Row grain | Fields |
| --- | --- | --- |
| `query_order_facts` | One row per order with matching customer and region dimensions, including orders without returns | `order_id`, `order_date`, `category`, `region`, `segment`, `country`, `order_amount`, `refund_amount`, `net_amount`, `returned_flag`, `return_count` |
| `query_return_facts` | One row per return event with matching order, customer and region dimensions | `return_id`, `order_id`, `return_date`, `reason`, `refund_amount`, `region`, `category`, `segment`, `country` |

Order counts and gross or net order amounts use order facts. The order view sums refund amounts and counts return events at the order and region grain before relating them to orders. For returned-order counts, use `returned_flag eq 1` and count `order_id`. Return rates use `avg(returned_flag)` with the order-period filter on `order_date`.

Refunds grouped over actual return events, return counts and reason filters use return facts. A refund group with no return events produces no row. Several return events for one order can produce repeated order IDs in a row listing, even for the same reason. Date filters on this view refer to `return_date`. Its columns deliberately omit order amounts.

Example typed request for returned orders by product category

```json
{
  "group_by": ["category"],
  "filters": [{"column": "returned_flag", "op": "eq", "value": 1}],
  "metrics": [{"op": "count", "column": "order_id", "alias": "returned_order_count"}]
}
```

Example typed request for refund amount grouped by customer segment

```json
{
  "group_by": ["segment"],
  "metrics": [{"op": "sum", "column": "refund_amount", "alias": "total_refund_amount"}]
}
```

Use live discovery to confirm that the tool and each requested field are present. The planner selects a row grain using the question's measure and time axis, with no relationship IDs or joins in tool arguments. The envelope has the same `rows`, `row_count`, and source metadata as other typed reads. The SQL fallback keeps its current grammar and restrictions.

## Distinct counts

Use `{"op":"count_distinct","column":"order_id","alias":"returned_order_count"}` on `query_return_facts` for distinct returned orders under return reason or return-date filters. Use `count(return_id)` for the number of events. One order can count once within each reason group it belongs to, so summing those groups can overstate distinct orders across reasons. For any-return counts by order date, `query_order_facts` and `returned_flag eq 1` already use the correct grain.

`query_orders` supports distinct buyer counts over its own dimensions and dates when the workspace grant and column classification allow access to `customer_id`. `query_customers` supports counting customer records over its own dimensions, and that population differs from buyers with qualifying orders. The reviewed order and return facts omit customer identifiers. Distinct buyers by joined dimensions such as country or segment, or by return attributes, require a separately reviewed aggregate at the requested grain to support those measures without projecting customer identifiers. Summing precomputed subgroup distinct counts can count a buyer more than once.

The distinct operator accepts one explicitly named readable column and ignores NULL values. It applies filters and trusted row scope before counting. Existing metric count, group count, output rows, scan cost, execution time, and rate limits still apply. The read-only SQL grammar is unchanged.

## Discovery and access

Authorized MCP tool descriptors expose `_meta.row_grain` as `order` or `return_event` and `_meta.source_dataset_ids` as the stable IDs of the orders, returns, customers and regions inputs. REST discovery has the same fields at the tool descriptor's top level. Query and describe results report those sources in lineage and audit records. The query dataset remains first in `sources`.

Discovery and execution require the actor's workspace grant to permit the requested view and all four sources. A scoped actor needs consistent region access on all four sources. The application binds the final view's region filter and the approved SQL joins carry that region through each relationship. Classification on a source column also affects derived fields. Restricting a join key hides the view because matches on that key affect its cardinality. Unexpected projected columns stay hidden. The two review views use the existing SQL and result budgets.

A Curator publication can expose `_meta.reviewed_view` with the approved source object, grouping columns and readable metric aliases. An authenticated Azure publication may provide `asset.reviewed_view.metrics` as an alias-to-input-column map so the backend can enforce source policy. The tool metadata exposes only the readable output aliases. Fixture metadata is derived from its validated publication definition.

## Measured backend evidence

The saved 32-question fixture benchmark reported 0/8 typed and 1/8 automatic join cases. Direct calls with manually selected arguments against the pre-change typed API matched 7/8 expected join results. The order-count-by-country case returned HTTP 422 because `country` was absent from order facts. This isolates a missing field from the planner's broader routing and argument errors.

Repeating those eight direct calls through the updated fixture backend matched 8/8. This measures the tool interface with manually selected arguments. The question-to-tool benchmark is run independently by Agent 4.

The multiple-return test adds a valid $25 return to an existing order and a $900 wrong-region event. For an unscoped analyst, the expected totals are 12 orders, five returned orders, six return events, $1,955 gross, $535 refunds and $1,420 net. For the South actor, the expected totals are six orders, four returned orders, five return events, $945 gross, $415 refunds and $530 net. Tests also assert repeated order IDs on the return grain, source ACL enforcement, PII propagation, and the MCP wire metadata.

```sh
.venv/backend/bin/python -m pytest -q tests/backend
backend/run-postgres-tests.sh
```

Both commands passed all 36 backend tests. The distinct-count regressions verify duplicate and NULL handling, region scopes, aliases, and denial after customer ID classification. The Curator regression uses the exact all-numeric-tail UUID from the failed run and verifies that it survives proposal, evaluation and repeated automation writes. A follow-up regression freezes a Curator observation, reloads the draft and publishes a proposal with the unchanged evidence ID. The Azure owner installed the matching SQL definitions in the workspace deployment files. The backend verification used the synthetic fixture data provider and a local Postgres 17 application database. Live Synapse remains subject to the prerequisites in the [deployment guide](../docs/deployment.md).
