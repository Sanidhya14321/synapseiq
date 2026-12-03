import os
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def make_stub(tmp_path):
    bin_path = tmp_path / "bin"
    bin_path.mkdir()
    reached = tmp_path / "make-called"
    make = bin_path / "make"
    make.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$RUNNER_TEST_MARKER"\nexit 23\n')
    make.chmod(0o700)
    env = {**os.environ, "PATH": f"{bin_path}{os.pathsep}{os.environ['PATH']}",
           "RUNNER_TEST_MARKER": str(reached)}
    return env, reached


def run_acceptance(state, env):
    return subprocess.run(
        ["bash", str(ROOT / "automation/fixture_acceptance.sh"), str(state)],
        cwd=ROOT, env=env, text=True, capture_output=True, check=False,
    )


@pytest.mark.parametrize("occupied", ["empty", "with_evidence", "symlink"])
def test_acceptance_rejects_occupied_state_before_starting(tmp_path, make_stub, occupied):
    env, reached = make_stub
    state = tmp_path / "existing"
    if occupied == "symlink":
        state.symlink_to(tmp_path / "missing_target", target_is_directory=True)
    else:
        state.mkdir()
    prior = state / "evaluation.json"
    if occupied == "with_evidence":
        prior.write_text("original receipt")
        (state / "backend.sqlite3").write_bytes(b"original database")

    result = run_acceptance(state, env)

    assert result.returncode == 2
    assert "Evidence path already exists" in result.stderr
    assert not reached.exists()
    if occupied == "with_evidence":
        assert prior.read_text() == "original receipt"
        assert (state / "backend.sqlite3").read_bytes() == b"original database"
    if occupied == "symlink":
        assert not (tmp_path / "missing_target").exists()


def test_acceptance_reserves_fresh_path_before_running_tests(tmp_path, make_stub):
    env, reached = make_stub
    state = tmp_path / "new parent" / "new state"
    result = run_acceptance(state, env)
    assert result.returncode == 23
    assert state.is_dir()
    assert reached.read_text() == "test\n"
    assert run_acceptance(state, env).returncode == 2


def test_fixture_launcher_rejects_an_existing_listener():
    import socket

    from automation.dev import require_available_ports

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        with pytest.raises(SystemExit, match=f"Cannot bind fixture port {port}"):
            require_available_ports([port])


def test_isolated_fixture_uses_its_own_oracle_role_and_rules(monkeypatch):
    from automation.dev import environment

    monkeypatch.setenv("AUTOMATION_RULES_FILE", "/test/other-rules.json")
    monkeypatch.setenv("AUTOMATION_READER_TOKEN_FILE", "/test/other-reader")
    monkeypatch.setenv("EVAL_SUITE_PATH", "/test/other-suite.json")
    monkeypatch.setenv("LOCAL_OPERATOR_TOKEN", "custom-test-operator")

    env = environment(isolated=True)

    assert env["LOCAL_OPERATOR_TOKEN"] == "dev-operator"
    assert not {"AUTOMATION_RULES_FILE", "AUTOMATION_READER_TOKEN_FILE", "EVAL_SUITE_PATH"}.intersection(env)
    assert environment()["LOCAL_OPERATOR_TOKEN"] == "custom-test-operator"
