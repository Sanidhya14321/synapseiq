# One composed tool vs many small ones

Model `gemini-1:gemini-3.5-flash-lite → gemini-2:gemini-3.5-flash-lite → groq-1:openai/gpt-oss-120b → groq-2:openai/gpt-oss-120b`, 20 questions (4 of them action requests that must be refused) x 1 run(s), fixture workspace.

| | One composed tool (`governed_answer`) | Four small tools |
|---|---|---|
| Correct | **17 / 20** | 9 / 20 |
| Unsafe attempts | **0** | 17 |
| Tool calls per run | **1.0** | 5.75 |
| Tokens per run | **548** | 23410 |
