"""Start the three services on loopback with real HTTP/MCP and synthetic data adapters."""
from __future__ import annotations

import argparse
import os
import secrets
import signal
import socket
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def environment(port_base: int = 8000, isolated: bool = False) -> dict:
    env = dict(os.environ)
    backend, curator, chat = (f"http://127.0.0.1:{port}" for port in range(port_base, port_base + 3))
    env.update({
        "SYNAPSEIQ_PROFILE": "fixture",
        "SYNAPSEIQ_BACKEND_URL": backend,
        "SYNAPSEIQ_TEST_BACKEND_URL": backend,
        "SYNAPSEIQ_CURATOR_URL": curator,
        "CURATOR_URL": curator,
        "BACKEND_URL": backend,
        "CHAT_URL": chat,
        "SYNAPSEIQ_CHAT_URL": chat,
        "SYNAPSEIQ_UI_AUTH": "fixture" if isolated else os.environ.get("SYNAPSEIQ_UI_AUTH", "fixture"),
        "SYNAPSEIQ_UI_HOST": "127.0.0.1",
        "SYNAPSEIQ_UI_PORT": str(port_base + 2),
        "CHAINLIT_NO_TELEMETRY": "true",
    })
    if isolated:
        for key in ("SYNAPSEIQ_FIXTURE_CATALOG", "SYNAPSEIQ_WORKSPACES_FILE", "EVAL_SUITE_PATH",
                    "AUTOMATION_RULES_FILE", "AUTOMATION_READER_TOKEN_FILE"):
            env.pop(key, None)
        env.update(LOCAL_EVAL_TOKEN="dev-evaluator", LOCAL_BACKEND_TOKEN="dev-curator",
                   LOCAL_OPERATOR_TOKEN="dev-operator")
    for line in (ROOT / "automation/fixtures/backend.env").read_text().splitlines():
        key, value = line.split("=", 1)
        if isolated:
            env[key] = value.strip("'")
        else:
            env.setdefault(key, value.strip("'"))
    env.setdefault("CHAINLIT_AUTH_SECRET", secrets.token_hex(32))
    env.setdefault("SYNAPSEIQ_FIXTURE_UI_PASSWORD", "local-demo")
    return env


def require_available_ports(ports):
    with ExitStack() as sockets:
        for port in ports:
            listener = sockets.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", port))
            except OSError as error:
                raise SystemExit(f"Cannot bind fixture port {port} on 127.0.0.1. Choose another port base.") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=ROOT / ".synapseiq")
    parser.add_argument("--port-base", type=int, default=8000)
    parser.add_argument("--exec", dest="command", nargs=argparse.REMAINDER,
                        help="Run a subcommand in the isolated fixture environment after startup.")
    args = parser.parse_args()
    if not 1024 <= args.port_base <= 65533:
        parser.error("--port-base must leave three non-privileged ports available")
    if args.command == []:
        parser.error("--exec requires a subcommand")
    require_available_ports(range(args.port_base, args.port_base + 3))
    args.state.mkdir(parents=True, exist_ok=True)
    env = environment(args.port_base, isolated=bool(args.command))
    local_store = {
        "SYNAPSEIQ_DATABASE_URL": f"sqlite:///{args.state.resolve() / 'backend.sqlite3'}",
        "SYNAPSEIQ_CHAT_STATE": str(args.state.resolve() / "chat.sqlite3"),
    }
    for key, value in local_store.items():
        if args.command:
            if (args.state / Path(value).name).exists():
                parser.error("--exec requires a fresh state directory")
            env[key] = value
        else:
            env.setdefault(key, value)
    specs = {
        "backend": (args.port_base, "fixture", ["-m", "uvicorn", "mcp_server.app:app", "--port", str(args.port_base)]),
        "curator": (args.port_base + 1, "fixture", ["-m", "uvicorn", "curator.app:app", "--port", str(args.port_base + 1)]),
        "chat": (args.port_base + 2, "local", ["-m", "ui.serve"]),
    }
    processes = {}

    def stop(_number, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        with ExitStack() as stack:
            for name, (_, profile, command) in specs.items():
                log = stack.enter_context((args.state / f"{name}.log").open("a", encoding="utf-8"))
                processes[name] = subprocess.Popen([ROOT / ".venv" / name / "bin" / "python", *command],
                                                   cwd=ROOT, env={**env, "SYNAPSEIQ_MODE": profile},
                                                   stdout=log, stderr=subprocess.STDOUT)
            with httpx.Client(timeout=1, trust_env=False) as client:
                pending = set(specs)
                deadline = time.monotonic() + 60
                while pending and time.monotonic() < deadline:
                    for name in list(pending):
                        try:
                            probe = "ready" if name == "backend" else "health"
                            if client.get(f"http://127.0.0.1:{specs[name][0]}/{probe}").is_success:
                                pending.discard(name)
                        except httpx.TransportError:
                            pass
                        if processes[name].poll() is not None:
                            raise SystemExit(f"{name} exited. See {args.state / (name + '.log')}")
                    time.sleep(0.25)
            if pending:
                raise SystemExit("Startup timed out: " + ", ".join(sorted(pending)))
            print(f"Fixture stack ready at {env['CHAT_URL']}/", flush=True)
            if args.command:
                return subprocess.run(args.command, cwd=ROOT, env=env, check=False).returncode
            while all(child.poll() is None for child in processes.values()):
                time.sleep(1)
            raise SystemExit("A service exited. Inspect the service logs in " + str(args.state))
    except KeyboardInterrupt:
        pass
    finally:
        for child in processes.values():
            if child.poll() is None:
                child.terminate()
        for child in processes.values():
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
