# Offline fixture replay

Use this sequence when the application is unavailable during the presentation. It summarizes recorded synthetic checks from the 28 November 2026 run.

1. **Dataset and model.** A fixture catalog event made `query_returns_nov` visible. The active MCP session received a tool-list notification. The same notification ID replayed without applying duplicates. A separate event removed the tool.
2. **Policy and jobs.** The South actor saw only South rows. The SQL policy rejected 20/20 inputs. The expensive-action checks required approval in 8/8 cases. A reviewed drift job produced the same job ID on replay and reported category PSI 0.31 from the synthetic provider.
3. **Curator.** The approved revenue view raised typed held-out accuracy from 16/32 to 18/32 while automatic mode held 20/32. The first correct answer through the new tool took 1.36 s. A separate wrong aggregate reduced automatic accuracy to 18/32. Automatic rollback restored it to 20/32. Glossary publication and a description rejection were exercised separately.

[Measured results and raw evidence](../../eval/results/README.md) · [Live demo runbook](runbook.md)
