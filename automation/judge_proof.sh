#!/usr/bin/env bash
# Fresh fixture stack -> protected-release story -> portable receipt -> offline check.
set -euo pipefail
state="${1:?Pass a new state directory}"
port="${2:-8150}"
if [[ -e "$state" ]]; then printf 'State path already exists: %s. Choose a new path.\n' "$state" >&2; exit 2; fi
mkdir -p -- "$(dirname -- "$state")" && mkdir -- "$state"
export SYNAPSEIQ_SPONSOR_TRACE=1 SYNAPSEIQ_REHEARSAL_DIR="$state/rehearsals"
.venv/curator/bin/python -m automation.dev --state "$state/stack" --port-base "$port" --exec \
  .venv/curator/bin/python -m automation.judge_proof --output "$state/receipt.json"
.venv/curator/bin/python -m eval.check_receipt "$state/receipt.json"
grep -h 'synapse_generated server=' "$state"/stack/*.log 2>/dev/null | tail -n 5 || true
