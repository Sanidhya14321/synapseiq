#!/usr/bin/env bash
set -euo pipefail
state="${1:?Pass a new state directory for acceptance evidence}"
port="${2:-8120}"
if [[ -e "$state" || -L "$state" ]]; then
  printf 'Evidence path already exists: %s. Choose a new path.\n' "$state" >&2
  exit 2
fi
mkdir -p -- "$(dirname -- "$state")"
# Reserve the leaf atomically before starting any checks or opening a database.
if ! mkdir -- "$state"; then
  printf 'Cannot reserve a fresh evidence directory: %s. Choose a new path.\n' "$state" >&2
  exit 2
fi

make test
export SYNAPSEIQ_EVIDENCE_PATH="$state/curator-evidence.json"
export SYNAPSEIQ_BENCHMARK_PATH="$state/evaluation.json"
.venv/curator/bin/python -m automation.dev --state "$state" --port-base "$port" --exec bash -eu -c '
  LOCAL_EVAL_TOKEN=dev-evaluator-compare .venv/curator/bin/python -m eval.run_eval \
    --policy --approval-fixtures --fixture-rows --output "$SYNAPSEIQ_BENCHMARK_PATH"
  make test-e2e
  make test-mcp-client
'

# Each independent oracle run gets its own fixture quota window.
.venv/curator/bin/python -m automation.dev --state "$state/metadata" --port-base "$port" --exec make test-metadata-e2e
export SYNAPSEIQ_SEMANTIC_EVIDENCE_PATH="$state/semantic-evidence.json"
export SYNAPSEIQ_ALTERNATE_EVIDENCE_PATH="$state/alternate-evidence.json"
.venv/curator/bin/python -m automation.dev --state "$state/semantic" --port-base "$port" --exec \
  .venv/curator/bin/python -m pytest -q tests/e2e/test_semantic_gain.py tests/e2e/test_alternate_analytics.py
