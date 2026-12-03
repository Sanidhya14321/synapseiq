"""Check project prerequisites without disclosing credential values or creating resources."""
import argparse
import os
from pathlib import Path
from urllib.parse import urlsplit

REQUIRED_LIVE = (
    "BACKEND_URL", "CHAT_URL", "CURATOR_URL", "SYNAPSE_FUNCTION_URL", "BACKEND_AUDIENCE",
    "SYNAPSE_AUDIENCE", "CURATOR_ENTRA_TENANT", "CURATOR_AUDIENCE", "CURATOR_AUTOMATION_OIDS",
    "CURATOR_AUTOMATION_WORKSPACES", "CURATOR_OPENAI_ENDPOINT", "CURATOR_EMBEDDINGS_DEPLOYMENT",
    "EVAL_TOKEN_FILE", "EVAL_SUITE_PATH",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("fixture", "azure"))
    profile = parser.parse_args().profile
    if profile == "fixture":
        missing = [str(path) for path in (Path(f".venv/{name}/bin/python")
                                        for name in ("backend", "curator", "chat")) if not path.is_file()]
    else:
        missing = [name for name in REQUIRED_LIVE if not os.getenv(name)]
        for name in ("EVAL_TOKEN_FILE", "EVAL_SUITE_PATH"):
            if value := os.getenv(name):
                if not Path(value).is_file():
                    missing.append(f"readable {name}")
        for name in ("BACKEND_URL", "CHAT_URL", "CURATOR_URL", "SYNAPSE_FUNCTION_URL", "CURATOR_OPENAI_ENDPOINT"):
            if value := os.getenv(name):
                url = urlsplit(value)
                if url.scheme != "https" or not url.hostname or url.username:
                    missing.append(f"HTTPS {name}")
    if missing:
        raise SystemExit(f"{profile} prerequisites missing or invalid: " + ", ".join(missing))
    print(f"{profile} prerequisites are present")


if __name__ == "__main__":
    main()
