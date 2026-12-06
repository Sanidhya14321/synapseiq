# Measured fixture results

[Protected release receipt, 6 December 2026](release-2026-12-06/README.md): gross-as-net blocked before activation, the corrected view rehearsed 11/11, approved by a second reviewer, served Ask through the Synapse-generated server, and rolled back. It can be verified offline.

[Latest query-quality acceptance, 29 November 2026](query-quality-2026-11-29/README.md) · [Prior query-review checkpoint](query-review-2026-11-29/README.md)

[Earlier fixture acceptance, 29 November 2026](acceptance-2026-11-29/README.md) · [Frozen baseline and reproduced automatic receipt](baseline-2026-11-28/README.md)

## Original measured run

Run date in India 28 November 2026. Python 3.12 on local macOS. The suite used real HTTP, MCP, LangGraph and the shared record API against synthetic data, model and job providers. The local planner was deterministic. These measurements describe this fixture profile.

## Held-out benchmark

| Mode | All questions | SQL-applicable questions | Median answer latency | Join cases |
| --- | ---: | ---: | ---: | ---: |
| Automatic | 20/32 (62.5%) | 50.0% | 38.2 ms | 1/8 |
| Typed tools | 16/32 (50.0%) | 33.3% | 36.9 ms | 0/8 |
| SQL fallback | 16/32 (50.0%) | 33.3% | 37.0 ms | 1/8 |

The 32 cases consist of eight single-table, eight join, eight business-definition and eight ML questions. Prediction tools are available in each mode and the SQL-applicable column excludes them. The low fixture join score and the proposal’s 85% target remain visible in the benchmark.

## Curator exercises

| Exercise | Automatic baseline | Automatic candidate | Automatic restored | Typed baseline → candidate |
| --- | ---: | ---: | ---: | ---: |
| Approved regional view | 20/32 | 20/32 | 20/32 | 16/32 → 18/32 |
| Regressed regional view | 20/32 | 18/32 | 20/32 | 16/32 → 16/32 |
| Versioned glossary pack | 20/32 | 20/32 | 20/32 | 16/32 → 16/32 |

The view’s first correct answer through the changed tool arrived after **1.36 s**. The first newly correct held-out business answer arrived after **1.40 s**. The wrong aggregate triggered automatic rollback and restored the automatic-mode baseline. A separate retail pack exercise published and rolled back glossary metadata and rejected a description proposal.

## Enforcement and verification

- SQL policy blocked **20/20** test requests. The authorized read control succeeded.
- The approval gate held **8/8** expensive fixture requests. Inline prediction succeeded without approval. The integration test also verifies an approved drift submission replays under the same job ID.
- Local checks passed with 57 service tests and eight end-to-end tests. The service command skips the separate running-stack test, which the end-to-end command runs. The backend suite separately passed 29 checks on local Postgres 17.
- Chrome passed fixture sign-in, governed rows, feedback, the Power BI project action, job decline, Curator approval and evaluation. The Azure templates compiled and synthetic rendering produced one notebook, six pipelines and three schedules.

Azure pipeline latency, Azure OpenAI answer accuracy, cloud cost, and customer satisfaction need a provisioned authorized deployment or pilot.

## Raw evidence

- [Fixture benchmark and policy checks](fixture-comparison.json)
- [Curator worker decisions and measured suite cases](fixture-curator.json)

Rerun the evidence against a fresh fixture stack:

```sh
LOCAL_EVAL_TOKEN=dev-evaluator-compare .venv/curator/bin/python -m eval.run_eval --policy --approval-fixtures --output .synapseiq/evaluation.json
SYNAPSEIQ_EVIDENCE_PATH=.synapseiq/curator-evidence.json make test-e2e
```
