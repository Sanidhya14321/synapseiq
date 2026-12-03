# Query review checkpoint, 29 November 2026

This isolated fixture checkpoint was measured before the broader query-quality follow-up. The standard benchmark has the same SHA-256 as the [previous acceptance run](../acceptance-2026-11-29/README.md).

| Mode | Overall | Single-table | Joins | Business | ML |
| --- | ---: | ---: | ---: | ---: | ---: |
| Automatic | 24/32 → 25/32 | 6/8 → 7/8 | 3/8 → 3/8 | 7/8 → 7/8 | 8/8 → 8/8 |
| Typed | 24/32 → 25/32 | 6/8 → 7/8 | 3/8 → 3/8 | 7/8 → 7/8 | 8/8 → 8/8 |
| SQL fallback | 23/32 → 25/32 | 6/8 → 7/8 | 2/8 → 3/8 | 7/8 → 7/8 | 8/8 → 8/8 |

Automatic and typed failures included four row-count mismatches, one projection-width mismatch, and two value mismatches. SQL fallback also had one clarification. At 78.1%, this checkpoint remained below the 85% target.

The isolated workflow passed 90 service tests and nine running-stack tests. The approved view passed four held-out executions. A deliberately incorrect view moved the automatic score from 25/32 to 23/32 and rolled back to 25/32. The isolated glossary exercise retained its 0/4 → 4/4 → 0/4 result. Bicep compilation, offline preflight, synthetic rendering, and the Chrome smoke also passed.

The runner rejected an existing state before invoking any checks. All previous receipt and database hashes remained unchanged. Regression checks covered an empty directory, a directory with prior evidence, a dangling symlink, and an occupied loopback port.

[Raw benchmark](fixture-comparison.json) · [Tier and failure deltas](baseline-delta.json) · [Curator and rollback receipts](curator-evidence.json) · [Glossary receipts](semantic-evidence.json)
