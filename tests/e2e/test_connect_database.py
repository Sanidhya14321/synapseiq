"""Connect a database SynapseIQ has never seen, start the stack as a user would, and check plain-English answers.

Needs PostgreSQL (automation/postgres.sh): SYNAPSEIQ_TEST_WAREHOUSE=postgresql://synapseiq@127.0.0.1:55432/postgres
"""
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest

SERVER = os.environ.get("SYNAPSEIQ_TEST_WAREHOUSE")
ROOT = Path(__file__).resolve().parents[2]
PORT = int(os.environ.get("SYNAPSEIQ_CONNECT_PORT_BASE", "8270"))
pytestmark = pytest.mark.skipif(not SERVER, reason="set SYNAPSEIQ_TEST_WAREHOUSE to a PostgreSQL server URL")

SCHEMA = """
CREATE TABLE customers (id int PRIMARY KEY, full_name text, email text, country text, plan text);
CREATE TABLE invoices (id int PRIMARY KEY, customer_id int REFERENCES customers(id), amount numeric(10,2),
                       status text, issued_on date);
INSERT INTO customers SELECT g, 'Customer '||g, 'c'||g||'@example.com', (ARRAY['India','Germany','USA','Brazil'])[1+g%4],
                             (ARRAY['Free','Pro','Team'])[1+g%3] FROM generate_series(1,40) g;
INSERT INTO invoices SELECT g, 1+g%40, round((20+(g*37)%480)::numeric,2), (ARRAY['paid','paid','open','void'])[1+g%4],
                            DATE '2026-01-01' + (g*3)%300 FROM generate_series(1,400) g;
"""


@pytest.fixture
def connected(tmp_path, request):
    signup = getattr(request, "param", None)
    name = "synapseiq_connect_" + uuid.uuid4().hex[:10]
    with psycopg.connect(SERVER, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    url = SERVER.rsplit("/", 1)[0] + "/" + name
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(SCHEMA)
    out = tmp_path / "connect"
    made = subprocess.run([str(ROOT / ".venv/backend/bin/python"), "-m", "automation.connect", url, "--workspace", "shop",
                           "--out", str(out), "--no-start", *(["--signup", signup] if signup else [])], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert made.returncode == 0, made.stderr
    assert "PII withheld  public.customers: full_name, email" in made.stdout
    env = {**os.environ, **{k: json.loads(v) for k, v in (line.split("=", 1) for line in (out / "connect.env").read_text().splitlines())}}
    stack = subprocess.Popen([str(ROOT / ".venv/curator/bin/python"), "-m", "automation.dev", "--state", str(out / "state"),
                              "--port-base", str(PORT)], cwd=ROOT, env=env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(90):
            try:
                if httpx.get(f"http://127.0.0.1:{PORT}/ready").is_success and httpx.get(f"http://127.0.0.1:{PORT + 2}/health").is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        yield url
    finally:
        os.killpg(stack.pid, signal.SIGTERM)
        stack.wait(30)
        with psycopg.connect(SERVER, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


def ask(question, mode="auto"):
    rid = str(uuid.uuid4())
    return httpx.post(f"http://127.0.0.1:{PORT + 2}/v1/chat/shop/ask", timeout=90,
                      headers={"Authorization": "Bearer dev-analyst", "X-Request-ID": rid},
                      json={"question": question, "thread_id": rid, "request_id": rid, "curator_opt_in": False,
                            "mode": mode}).json()


def truth(url, sql):
    with psycopg.connect(url) as conn:
        return {str(row[0]): float(row[1]) for row in conn.execute(sql)}


def test_connected_database_answers_plain_english_with_policy(connected):
    expect = {
        "Total amount by status": "SELECT status, SUM(amount) FROM invoices GROUP BY 1",
        "How many customers per country": "SELECT country, COUNT(*) FROM customers GROUP BY 1",
        "Count invoices by status": "SELECT status, COUNT(*) FROM invoices GROUP BY 1",
        "Count customers by plan": "SELECT plan, COUNT(*) FROM customers GROUP BY 1",
        "Monthly total amount": "SELECT to_char(date_trunc('month', issued_on), 'YYYY-MM-DD'), SUM(amount) FROM invoices GROUP BY 1",
    }
    for question, sql in expect.items():
        turn = ask(question)
        assert turn["status"] == "success", (question, turn.get("answer"))
        rows = turn["result"]["rows"]
        got = {str(list(row.values())[0]): float(list(row.values())[1]) for row in rows}
        assert got == pytest.approx(truth(connected, sql)), question
    paid = ask("Average amount for paid invoices")["result"]["rows"][0]
    assert list(paid.values())[0] == pytest.approx(truth(connected, "SELECT 'x', AVG(amount) FROM invoices WHERE status='paid'")["x"])
    own = ask("SELECT status, AVG(amount) AS avg_amount FROM public.invoices GROUP BY status", "sql")
    assert own["status"] == "success", own.get("answer")  # an analyst's own SQL runs as written
    assert {r["status"]: r["avg_amount"] for r in own["result"]["rows"]} == pytest.approx(
        truth(connected, "SELECT status, AVG(amount) FROM invoices GROUP BY 1"))
    assert ask("SELECT full_name, email FROM public.customers", "sql")["status"] != "success"
    unclear = ask("How are we doing?")
    assert unclear["status"] == "clarification" and unclear.get("choices")
    pii = httpx.post(f"http://127.0.0.1:{PORT}/v1/workspaces/shop/tools/run_readonly_sql", headers={"Authorization": "Bearer dev-analyst"},
                     json={"arguments": {"sql": "SELECT email FROM public.customers"}})
    assert pii.status_code == 403 and pii.json()["error"]["code"] == "pii_policy"


@pytest.mark.parametrize("connected", ["acme.com"], indirect=True)
def test_self_serve_signup_from_the_web_workspace(connected):
    """A stranger opens the page, creates an account, signs in and asks: no grants file edited, no demo users."""
    web, ui = f"http://127.0.0.1:{PORT + 2}", {"X-SynapseIQ-UI": "1"}
    config = httpx.get(f"{web}/workspace/api/config").json()
    assert config["accounts"] and config["signup"] == {"signup": True, "domains": ["acme.com"]}
    rejected = httpx.post(f"{web}/workspace/api/signup", headers=ui,
                          json={"email": "eve@gmail.com", "password": "correct horse battery"})
    assert rejected.status_code == 403 and rejected.json()["error"]["code"] == "domain_not_allowed"
    with httpx.Client(base_url=web, timeout=90) as owner:
        made = owner.post("/workspace/api/signup", headers=ui,
                          json={"email": "ana@acme.com", "password": "correct horse battery", "name": "Ana"})
        assert made.status_code == 200, made.text
        assert "reviewer" in made.json()["workspaces"]["shop"]  # first account owns the workspace
        assert owner.post("/chat/login", data={"username": "ana@acme.com", "password": "wrong password"}).status_code == 401
        assert owner.post("/chat/login", data={"username": "ana@acme.com", "password": "correct horse battery"}).is_success
        session = owner.get("/workspace/api/session").json()
        assert session["workspaces"][0]["id"] == "shop"
        rid = str(uuid.uuid4())
        turn = owner.post("/workspace/api/shop/ask", headers=ui, json={
            "question": "Count invoices by status", "thread_id": rid, "request_id": rid}).json()
        assert turn["status"] == "success", turn
        token = owner.post("/workspace/api/tokens", headers=ui, json={"name": "Cursor", "days": 7})
        assert token.status_code == 200 and token.json()["token"].startswith("siq_pat_")
    member = httpx.post(f"{web}/workspace/api/signup", headers=ui,
                        json={"email": "ben@acme.com", "password": "another long password"}).json()
    assert member["workspaces"]["shop"] == ["reader", "sql", "analyst"]
