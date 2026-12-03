# Fixture acceptance, 29 November 2026

The services ran on local loopback with fresh SQLite state. The app used real HTTP, MCP and LangGraph, a deterministic planner, and synthetic data, model and job providers. The evaluator retained benchmark references and sent only questions and mode settings to chat, with Curator contribution off.

## Standard sealed suite

| Mode | Overall | Single-table | Joins | Business | ML | Final median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Automatic | 20/32 → 24/32 | 6/8 → 6/8 | 1/8 → 3/8 | 5/8 → 7/8 | 8/8 → 8/8 | 35.88 ms |
| Typed | 16/32 → 24/32 | 6/8 → 6/8 | 0/8 → 3/8 | 2/8 → 7/8 | 8/8 → 8/8 | 36.05 ms |
| SQL fallback | 16/32 → 23/32 | 6/8 → 6/8 | 1/8 → 2/8 | 1/8 → 7/8 | 8/8 → 8/8 | 36.23 ms |

The original 28 November full receipt has a suite version and case IDs. The separately reproduced automatic baseline and the final run have the same suite SHA-256. At 75%, the final automatic and typed scores fall short of the proposal’s 85% target. Joins are the weakest tier.

| Mode | Final failure counts |
| --- | --- |
| Automatic | Four row-count mismatches, one projection-width mismatch, three value mismatches |
| Typed | Four row-count mismatches, one projection-width mismatch, three value mismatches |
| SQL fallback | Four clarifications, one row-count mismatch, one projection-width mismatch, three value mismatches |

## Reviewer decisions

- The approved regional view returned correct results in four held-out executions. The first correct answer through the changed tool took 1.26 seconds. These questions had correct answers before the review, so publication preserved the standard score.
- The deliberately wrong revision failed all four executions through the changed view. Automatic mode went from 24/32 to 22/32 and returned to 24/32 after automatic rollback. A separate unit test verifies that a candidate with zero artifact executions is reverted and marked unverified.
- On a separate four-question vocabulary holdout, the reviewer-approved glossary term improved automatic, typed and SQL-fallback scores from 0/4 to 4/4 per mode. Scores returned to 0/4 after glossary rollback. The four vocabulary questions are independent of the standard benchmark.

## Verification

- `make fixture-acceptance STATE=.synapseiq/acceptance-publication-1129 PORT_BASE=8130` passed 80 service tests and nine running-stack tests. The service-only command skips the running-stack experience check, which executes during integration.
- The backend owner verified 34 tests on local PostgreSQL 17. The Chrome smoke passed sign-in, governed results, feedback, PBIP export, drift decline and Curator review.
- The fixture suite blocked 20/20 SQL policy probes and required approval for 8/8 expensive-action requests.
- Bicep compiled. Local Azure preflight and artifact rendering passed with synthetic inputs. Live Azure, external-channel exercises, Docker Engine runs and hosted GitHub Actions remain pending.

## Raw receipts

- [Frozen baseline](../baseline-2026-11-28/README.md) and [independent coordinator checkpoint](coordinator-intermediate.json)
- [Standard fixture comparison](fixture-comparison.json) and [mode and tier deltas](baseline-delta.json)
- [Curator view and rollback evidence](curator-evidence.json) and [independent vocabulary evidence](semantic-evidence.json)
- [Live prerequisites and verification commands](../../../docs/deployment.md)
