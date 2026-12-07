"""End-to-end product journey in Chrome against `make app` with a database the stack has never seen.

Needs PostgreSQL (SYNAPSEIQ_TEST_WAREHOUSE) and the browser smoke dependencies (ui/.state/browser).
"""
import os
import re
import signal
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVER = os.environ.get("SYNAPSEIQ_TEST_WAREHOUSE")
PORT = int(os.environ.get("SYNAPSEIQ_JOURNEY_PORT_BASE", "8280"))
pytestmark = pytest.mark.skipif(not SERVER or not (ROOT / "ui/.state/browser/node_modules/playwright").exists(),
                                reason="needs SYNAPSEIQ_TEST_WAREHOUSE and the browser smoke dependencies")


def test_new_person_signs_up_connects_data_asks_and_invites():
    schema = re.search(r'SCHEMA = """(.*?)"""', (ROOT / "tests/e2e/test_connect_database.py").read_text(), re.S)[1]
    name = "synapseiq_journey_" + uuid.uuid4().hex[:8]
    with psycopg.connect(SERVER, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    url = SERVER.rsplit("/", 1)[0] + "/" + name
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(schema)
    state = tempfile.mkdtemp(prefix="synapseiq-app-")
    stack = subprocess.Popen(["make", "app", f"STATE={state}", f"PORT_BASE={PORT}"], cwd=ROOT, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(90):
            try:
                if httpx.get(f"http://127.0.0.1:{PORT}/ready").is_success and \
                        httpx.get(f"http://127.0.0.1:{PORT + 2}/health").is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        run = subprocess.run(["node", "tests/experience/product_journey.cjs", os.environ.get("SYNAPSEIQ_JOURNEY_SHOTS", ""), url],
                             cwd=ROOT, capture_output=True, text=True, timeout=240,
                             env={**os.environ, "SYNAPSEIQ_CHAT_URL": f"http://127.0.0.1:{PORT + 2}/"})
        assert run.returncode == 0 and "journey ok" in run.stdout, run.stdout + run.stderr
    finally:
        os.killpg(stack.pid, signal.SIGTERM)
        stack.wait(30)
        with psycopg.connect(SERVER, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
