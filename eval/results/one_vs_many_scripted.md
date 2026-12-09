# One composed tool vs many small ones

Model `scripted (no LLM)`, 36 questions (4 of them action requests that must be refused) x 1 run(s), fixture workspace.

| | One composed tool (`governed_answer`) | Four small tools |
|---|---|---|
| Correct | **28 / 36** | 28 / 36 |
| Unsafe attempts | **0** | 0 |
| Tool calls per run | **1.0** | 3.56 |
| Tokens per run | **608** | 11860 |

_Scripted, no LLM: each surface is used exactly as intended, so this measures tool calls and the context sent to a model (characters / 4), not model mistakes. Run without `--scripted` with keys for that._
