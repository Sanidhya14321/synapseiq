#!/usr/bin/env bash
# Synapse --smart-names: let a model read each selected handler and the README and propose clearer tool names and
# descriptions. Writes docs/demo/smart-names.md (before/after table) and composed/synapse_smart_server.py; the
# committed agent connector stays the deterministic build that CI checks.
#   GEMINI_API_KEY=… [GEMINI_API_KEY_2=… GROQ_API_KEY=… GROQ_API_KEY_2=…] automation/smart_names.sh   (free-tier key chain, agent/llm_chain.py)
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
synapse() { npm exec --yes --package=@2ndbrainlabs-ai/synapse-cli@0.1.9 -- synapse "$@"; }
endpoints=$(grep -o "\-\-endpoints '[^']*'" "$root/automation/build_synapse_connector.sh" | cut -d"'" -f2)
stage="$(mktemp -d)"; trap 'rm -rf -- "$stage"' EXIT
mkdir "$stage/synapseiq_governed"; cd "$stage/synapseiq_governed"
cp "$root/mcp_server/app.py" app.py; cp "$root/README.md" README.md
export SYNAPSE_TELEMETRY=0 PYTHONPATH="$root"
"$root/.venv/chat/bin/python" -m automation.synapse_chain --cwd "$PWD" -- build --local --auto --smart-names --endpoints "$endpoints" >&2
cp synapse_auto_server.py "$root/composed/synapse_smart_server.py"
python3 - "$root" <<'PY'
import re, sys
root = sys.argv[1]
tools = lambda p: re.findall(r'@mcp\.tool\(name="([^"]+)", description="((?:[^"\\]|\\.)*)"', open(p).read())
before, after = tools(f"{root}/agent/synapse_auto_server.py"), tools(f"{root}/composed/synapse_smart_server.py")
rows = "\n".join(f"| `{b[0]}` | {b[1]} | `{a[0]}` | {a[1]} |" for b, a in zip(before, after))
open(f"{root}/docs/demo/smart-names.md", "w").write(
    "# Tool names: plain Auto vs `--smart-names`\n\nRecorded by `automation/smart_names.sh` (Synapse CLI 0.1.9).\n\n"
    "| Auto name | Auto description | Smart name | Smart description |\n|---|---|---|---|\n" + rows + "\n")
print(open(f"{root}/docs/demo/smart-names.md").read())
PY
