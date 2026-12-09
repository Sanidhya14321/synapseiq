"""Run a `synapse build --local` that needs a model on the free-tier key chain, falling back key by key.

  python3 -m automation.synapse_chain [--cwd DIR] -- build --local --custom -q "..."

Tries GEMINI_API_KEY, GEMINI_API_KEY_2, GROQ_API_KEY, GROQ_API_KEY_2 in order (agent/llm_chain.py) and stops at the
first build that succeeds. Keys go to the CLI through its environment only; nothing is saved (no --save-key).
"""
import argparse
import os
import subprocess
import sys

from agent.llm_chain import synapse_envs

CLI = os.environ.get("SYNAPSEIQ_SYNAPSE_CLI", "@2ndbrainlabs-ai/synapse-cli@0.1.9")


def main(argv=None):
    os.environ.setdefault("SYNAPSEIQ_DOTENV", "1")  # keys may come from the repo's .env
    parser = argparse.ArgumentParser()
    parser.add_argument("--cwd", default=".")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    opts = parser.parse_args(argv)
    args = opts.args[1:] if opts.args[:1] == ["--"] else opts.args
    chain = synapse_envs()
    if not chain:
        sys.exit("Set GEMINI_API_KEY, GEMINI_API_KEY_2, GROQ_API_KEY or GROQ_API_KEY_2.")
    base = {k: v for k, v in os.environ.items() if not k.startswith("SYNAPSE_LLM_")}
    for name, env in chain:
        print(f"synapse {' '.join(args[:3])} … on {name} ({env['SYNAPSE_LLM_MODEL']})", file=sys.stderr)
        run = subprocess.run(["npm", "exec", "--yes", f"--package={CLI}", "--", "synapse", *args], cwd=opts.cwd,
                             env={**base, "SYNAPSE_TELEMETRY": "0", **env})
        if run.returncode == 0:
            print(f"built on {name}", file=sys.stderr)
            return
        print(f"{name} failed (exit {run.returncode}); trying the next key", file=sys.stderr)
    sys.exit("Every key in the chain failed.")


if __name__ == "__main__":
    main()
