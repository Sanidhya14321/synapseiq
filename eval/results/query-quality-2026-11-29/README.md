# Query-quality acceptance, 29 November 2026

The unchanged 32-question fixture suite reached **32/32 overall and 8/8 joins in all three modes**. The standard suite SHA-256 matches both earlier acceptance receipts.

`52d9d1439f915640868307bf7edd5bb31d1f2d560178a5bbd44c75f55f0b81fc`

## Change since the query-review checkpoint

| Mode | Overall | Single-table | Joins | Business | ML | Latest median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Automatic | 25/32 → 32/32 | 7/8 → 8/8 | 3/8 → 8/8 | 7/8 → 8/8 | 8/8 → 8/8 | 43.14 ms |
| Typed | 25/32 → 32/32 | 7/8 → 8/8 | 3/8 → 8/8 | 7/8 → 8/8 | 8/8 → 8/8 | 43.00 ms |
| SQL fallback | 25/32 → 32/32 | 7/8 → 8/8 | 3/8 → 8/8 | 7/8 → 8/8 | 8/8 → 8/8 | 43.60 ms |

The completed fixture run exceeded the 85% accuracy target. It recorded zero remaining standard-suite failures. The preserved 31/32 checkpoint had a grouping projection omission. Its independent alternate check also exposed a related grouping-modifier omission.

The separate oracle passed **24/24** comparisons across eight independent phrasings and three modes. It derives expected rows from the original synthetic orders, customers and returns, and verifies the ordered ranking result. It covers numeric superlatives, customer-related refund aggregations, return-event counting, ranked projections with numeral and spelled limits, net income, and order-owned grouping dimensions.

## Broader verification

- A full fresh acceptance run passed **95 service tests and 10 running-stack tests**. The service-only command skips the live fixture experience test that the acceptance command runs separately. The backend owner also reported 36 passes on local PostgreSQL 17.
- The approved view returned correct rows in all six held-out executions against it. Automatic mode remained 32/32.
- The deliberately wrong view failed all six executions against it. Automatic mode fell from 32/32 to 29/32 and automatic rollback restored 32/32.
- The independent glossary holdout went from 0/4 to 4/4 in each mode after a reviewer approved its definition and returned to 0/4 after rollback.
- All 20 SQL policy probes were blocked. All eight expensive-action probes required approval. Chrome passed sign-in, governed answers, feedback, PBIP export, drift decline and Curator review.
- Reusing the acceptance path failed before any checks ran. SHA-256 verified that the four evidence files and the SQLite database stayed unchanged. The launcher also rejects an occupied loopback port.
- Bicep compilation, offline Azure preflight and synthetic Synapse artifact rendering passed. The reviewed release remains at fixture acceptance. Cloud deployment, external channels, Docker Engine and GitHub workflow execution still need their respective prerequisites.

## Evidence and reproduction

```sh
make fixture-acceptance STATE=.synapseiq/query-quality-new PORT_BASE=8270
```

Choose an unused state directory and three available loopback ports for every new run.

- [Prior query-review checkpoint](../query-review-2026-11-29/README.md) · [Sealed benchmark](fixture-comparison.json) · [Per-tier deltas](baseline-delta.json)
- [Independent analytics oracle](alternate-evidence.json) · [Curator coverage and rollback](curator-evidence.json) · [Independent glossary holdout](semantic-evidence.json)
- [31/32 checkpoint benchmark](checkpoint-benchmark.json) · [Checkpoint alternate receipt](checkpoint-alternates.json)
- [Live prerequisites and verification commands](../../../docs/deployment.md#remaining-verification)
