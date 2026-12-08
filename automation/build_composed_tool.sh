#!/usr/bin/env bash
# Synapse Custom mode: compose the answer pipeline (composed/answer_pipeline.py) into ONE MCP tool,
# governed_answer, written to composed/governed_answer_server.py. Custom mode reads function source and needs a
# model that follows a strict schema, so it runs on YOUR key with --local (code never goes to Synapse).
#   ANTHROPIC_API_KEY=... automation/build_composed_tool.sh       (or GROQ_API_KEY / OPENAI_API_KEY / OPENROUTER_API_KEY)
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
synapse() { npm exec --yes --package=@2ndbrainlabs-ai/synapse-cli@0.1.9 -- synapse "$@"; }
if   [[ -n "${ANTHROPIC_API_KEY:-}"  ]]; then provider=anthropic
elif [[ -n "${OPENAI_API_KEY:-}"     ]]; then provider=openai
elif [[ -n "${GROQ_API_KEY:-}"       ]]; then provider=groq
elif [[ -n "${OPENROUTER_API_KEY:-}" ]]; then provider=openrouter
else echo "Set ANTHROPIC_API_KEY, OPENAI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY." >&2; exit 2; fi
stage="$(mktemp -d)"; trap 'rm -rf -- "$stage"' EXIT
mkdir -p "$stage/synapseiq_composed/composed" "$stage/synapseiq_composed/agent"
cp "$root/composed/answer_pipeline.py" "$stage/synapseiq_composed/composed/"
touch "$stage/synapseiq_composed/composed/__init__.py"
cd "$stage/synapseiq_composed"
export SYNAPSE_TELEMETRY=0
synapse model set "$provider" >&2
synapse build --local --custom --server-name governed_answer -q \
  "Compose list_governed_tools, plan_question, run_governed_tool, verify_result and answer_receipt from composed/answer_pipeline.py into one read-only tool governed_answer(question, workspace): refuse questions that ask for an action (retrain, submit, delete, update, approve), list only read tools, plan, run under the caller's policy, verify the result against the plan's contract, and return the rows with a receipt, a clarification when the question is ambiguous, or the refusal code." >&2
out=$(ls -t ./*_server.py | head -1)
cp "$out" "$root/composed/governed_answer_server.py"
echo "Wrote composed/governed_answer_server.py ($provider). Next: .venv/chat/bin/python -m eval.one_vs_many" >&2
