#!/usr/bin/env bash
# Synapse Custom mode: compose the answer pipeline (composed/answer_pipeline.py) into ONE MCP tool,
# governed_answer, written to composed/governed_answer_server.py. Custom mode reads function source and needs a
# model that follows a strict schema, so it runs on YOUR key with --local (code never goes to Synapse).
#   GEMINI_API_KEY=… [GEMINI_API_KEY_2=… GROQ_API_KEY=… GROQ_API_KEY_2=…] automation/build_composed_tool.sh       (free-tier key chain, agent/llm_chain.py)
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
synapse() { npm exec --yes --package=@2ndbrainlabs-ai/synapse-cli@0.1.9 -- synapse "$@"; }
stage="$(mktemp -d)"; trap 'rm -rf -- "$stage"' EXIT
mkdir -p "$stage/synapseiq_composed/composed" "$stage/synapseiq_composed/agent"
cp "$root/composed/answer_pipeline.py" "$stage/synapseiq_composed/composed/"
touch "$stage/synapseiq_composed/composed/__init__.py"
cd "$stage/synapseiq_composed"
export SYNAPSE_TELEMETRY=0 PYTHONPATH="$root"
"$root/.venv/chat/bin/python" -m automation.synapse_chain --cwd "$PWD" -- build --local --custom --server-name governed_answer -q \
  "Compose is_action, list_governed_tools, is_read, plan_question, run_governed_tool, verify_result and answer_receipt from composed/answer_pipeline.py into one read-only tool governed_answer(question, workspace). First, if is_action(question) is true, return status action_not_supported and say a reviewer must approve it in SynapseIQ (do not write your own keyword check). Otherwise list the tools and keep those where is_read is true, plan with plan_question, return status clarification with the plan's clarify text when it picks no tool, run the planned tool under the caller's policy, return status refused with the error when the result has an error, verify with verify_result and return status unverified with the reason unless it is ok, and finally return status answered with the result rows and the answer_receipt." >&2
out=$(ls -t ./*_server.py | head -1)
cp "$out" "$root/composed/governed_answer_server.py"
echo "Wrote composed/governed_answer_server.py . Next: .venv/chat/bin/python -m eval.one_vs_many" >&2
