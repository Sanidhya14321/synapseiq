#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
state="${1:?Pass a fresh fixture state directory}"
ports="${2:-8150}"
env -u SYNAPSEIQ_TOOL_TRANSPORT SYNAPSEIQ_SPONSOR_TRACE=1 .venv/curator/bin/python -m automation.dev \
  --state "$state" --port-base "$ports" --exec \
  .venv/chat/bin/python -m automation.judge_demo "$state/returns-receipt.json"
