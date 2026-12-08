"""Self-serve sign-up: owner election, domain limits, sessions, logout and abuse limits."""
import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.accounts import check_password, hash_password
from mcp_server.app import create_app
from tests.backend.test_backend import client, configured  # noqa: F401  (pytest fixtures)

BASE = "/v1/workspaces/retail"


@pytest.fixture
def open_signup(monkeypatch, configured):  # noqa: F811
    monkeypatch.setenv("SYNAPSEIQ_SIGNUP_WORKSPACES", '{"retail": {"roles": ["reader", "sql", "analyst"]}}')
    monkeypatch.setenv("SYNAPSEIQ_SIGNUP_DOMAINS", "acme.com")
    with TestClient(create_app()) as client:
        for _ in range(40):
            if client.get("/ready").is_success:
                break
            time.sleep(0.05)
        yield client


def signup(client, email, password="correct horse battery", name=""):
    return client.post("/v1/accounts/signup", json={"email": email, "password": password, "name": name})


def login(client, email, password="correct horse battery"):
    return client.post("/v1/accounts/login", json={"email": email, "password": password})


def test_password_hashes_are_salted_and_checked():
    first, second = hash_password("same password"), hash_password("same password")
    assert first != second and check_password("same password", first) and not check_password("other", first)


def test_signup_elects_one_owner_then_analysts_and_sessions_carry_roles(open_signup):
    client = open_signup
    assert client.get("/v1/accounts/config").json() == {"signup": True, "domains": ["acme.com"]}
    owner = signup(client, "Ana@Acme.com", name="Ana")
    assert owner.status_code == 200, owner.text
    assert {"reviewer", "approver"} <= set(owner.json()["workspaces"]["retail"])
    member = signup(client, "ben@acme.com").json()
    assert member["workspaces"]["retail"] == ["reader", "sql", "analyst"]
    assert signup(client, "ana@acme.com").status_code == 409  # emails are case-insensitive
    assert signup(client, "eve@gmail.com").json()["error"]["code"] == "domain_not_allowed"
    assert signup(client, "cy@acme.com", password="1234567890123").json()["error"]["code"] == "weak_password"
    assert signup(client, "not-an-email", password="correct horse battery").status_code == 422

    assert login(client, "ben@acme.com", "wrong password!").status_code == 401
    assert login(client, "nobody@acme.com").status_code == 401  # same error for unknown accounts
    session = login(client, "ben@acme.com").json()
    bearer = {"Authorization": f"Bearer {session['token']}"}
    assert session["token"].startswith("siq_ses_") and "password" not in str(session)
    spaces = client.get("/v1/workspaces", headers=bearer).json()["workspaces"]
    assert spaces[0]["id"] == "retail" and "reviewer" not in spaces[0]["roles"]
    answer = client.post(f"{BASE}/tools/query_orders", headers=bearer,
                         json={"arguments": {"metrics": [{"op": "count", "alias": "n"}]}})
    assert answer.status_code == 200, answer.text
    made = client.post("/v1/tokens", json={"name": "Cursor"}, headers=bearer)  # accounts can mint AI-tool tokens
    assert made.status_code == 200 and made.json()["token"].startswith("siq_pat_")
    assert client.post("/v1/accounts/logout", headers=bearer).json() == {"signed_out": True}
    assert client.get("/v1/workspaces", headers=bearer).status_code == 401


def test_login_attempts_are_rate_limited(open_signup):
    client = open_signup
    signup(client, "dee@acme.com")
    codes = [login(client, "dee@acme.com", "wrong password!").status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and 429 in codes[10:]


def test_signup_is_off_unless_configured(client):  # noqa: F811  # the regular fixture app has no sign-up workspaces
    assert client.get("/v1/accounts/config").json()["signup"] is False
    assert signup(client, "x@acme.com").status_code == 404


def bearer(client, email):
    return {"Authorization": f"Bearer {login(client, email).json()['token']}"}


def roles(client, headers, workspace="retail"):
    return next((w["roles"] for w in client.get("/v1/workspaces", headers=headers).json()["workspaces"]
                 if w["id"] == workspace), None)


def test_owners_invite_teammates_by_email_before_they_sign_up(open_signup):
    client = open_signup
    signup(client, "ana@acme.com"), signup(client, "ben@acme.com")
    ana, ben = bearer(client, "ana@acme.com"), bearer(client, "ben@acme.com")
    invited = client.post(f"{BASE}/members", headers=ana, json={"email": "Cy@Acme.com", "role": "owner"})
    assert invited.status_code == 200, invited.text
    assert client.post(f"{BASE}/members", headers=ben, json={"email": "dee@acme.com"}).status_code == 403  # analysts can't
    signup(client, "cy@acme.com")
    cy = bearer(client, "cy@acme.com")
    assert "reviewer" in roles(client, cy)  # the invite applied at sign-up
    listed = client.get(f"{BASE}/members", headers=ana).json()["members"]
    assert [m["email"] for m in listed] == ["cy@acme.com"] and listed[0]["role"] == "owner"
    pat = client.post("/v1/tokens", headers=ana, json={"name": "Cursor"}).json()["token"]
    assert client.post(f"{BASE}/members", headers={"Authorization": f"Bearer {pat}"},
                       json={"email": "eve@acme.com"}).status_code == 403  # AI-tool tokens can't manage people
    assert client.delete(f"{BASE}/members/{listed[0]['id']}", headers=ana).status_code == 200
    assert "reviewer" not in roles(client, cy)


SERVER = os.environ.get("SYNAPSEIQ_TEST_WAREHOUSE")


@pytest.mark.skipif(not SERVER, reason="set SYNAPSEIQ_TEST_WAREHOUSE to a PostgreSQL server URL")
def test_connect_a_database_from_the_api_and_keep_it_across_restarts(open_signup):
    import psycopg
    name = "synapseiq_src_" + uuid.uuid4().hex[:8]
    with psycopg.connect(SERVER, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    url = SERVER.rsplit("/", 1)[0] + "/" + name
    try:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("CREATE TABLE tickets (id int, priority text, team text, email text, hours numeric, card text);"
                         "INSERT INTO tickets SELECT g, (ARRAY['low','high'])[1+g%2], (ARRAY['web','billing','api'])[1+g%3],"
                         " 'u'||g||'@x.io', g%7, (ARRAY['Backlog','Doing','Done'])[1+g%3] FROM generate_series(1,60) g")
        client = open_signup
        signup(client, "ana@acme.com")
        ana = bearer(client, "ana@acme.com")
        bad = client.post("/v1/sources", headers=ana, json={"name": "Support", "url": SERVER.rsplit("/", 1)[0] + "/nope_db"})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "connection_failed"
        made = client.post("/v1/sources", headers=ana, json={"name": "Support desk", "url": url})
        assert made.status_code == 200, made.text
        body = made.json()
        assert body["workspace"] == "support_desk" and body["pii"] == {"public.tickets": ["email", "card"]}
        assert "postgresql://" not in str(client.get("/v1/sources", headers=ana).json())  # URL never returned
        assert "password" not in str(body) and "reviewer" in roles(client, ana, "support_desk")
        tool = client.post("/v1/workspaces/support_desk/tools/query_tickets", headers=ana, json={"arguments": {
            "metrics": [{"op": "count", "alias": "n"}], "group_by": ["team"]}})
        assert tool.status_code == 200, tool.text
        assert sorted(r["n"] for r in tool.json()["rows"]) == [20, 20, 20]
        from agent.schema_planner import schema_plan  # the README's "Count tickets by priority" plans from this schema
        tools = client.get("/v1/workspaces/support_desk/tools", headers=ana).json()["tools"]
        assert schema_plan("Count tickets by priority", tools) == ("query_tickets", {
            "metrics": [{"op": "count", "alias": "count"}], "group_by": ["priority"]})
        assert schema_plan("How many tickets per team", tools)[1]["group_by"] == ["team"]
        assert "support_desk" in [w["id"] for w in client.get(  # the Curator service can work here too
            "/v1/workspaces", headers={"Authorization": "Bearer fixture-curator"}).json()["workspaces"]]
        if os.environ.get("SYNAPSEIQ_SYNAPSE_BUILD", "1") == "1":
            assert_synapse_server(client, ana, url)
        ben_signed = signup(client, "ben@acme.com")
        assert ben_signed.status_code == 200
        ben = bearer(client, "ben@acme.com")
        assert roles(client, ben, "support_desk") is None  # not shared yet
        client.post("/v1/workspaces/support_desk/members", headers=ana, json={"email": "ben@acme.com"})
        assert roles(client, ben, "support_desk") == ["analyst", "reader", "sql"]
        # Column access requests: an analyst asks, someone else (the owner) decides, the column is released.
        base = "/v1/workspaces/support_desk/access-requests"
        assert client.post(base, headers=ben, json={"table": "public.tickets", "column": "priority",
                                                     "reason": "need it"}).status_code == 404  # not withheld
        assert client.post(base, headers=ben, json={"table": "public.tickets", "column": "email", "reason": "please"
                                                     }).json()["error"]["code"] == "always_withheld"
        asked = client.post(base, headers=ben, json={"table": "public.tickets", "column": "card",  # a kanban card
                                                      "reason": "It is the board column, not a payment card."})
        assert asked.status_code == 200, asked.text
        request_id = asked.json()["id"]
        assert [r["id"] for r in client.get(base, headers=ana).json()["requests"]] == [request_id]
        assert client.post(f"{base}/{request_id}", headers=ben, json={"decision": "approved"}).status_code == 403
        assert client.post(f"{base}/{request_id}", headers=ana, json={"decision": "approved"}).json()["status"] == "approved"
        assert client.post(f"{base}/{request_id}", headers=ana, json={"decision": "declined"}).status_code == 409
        released = client.post("/v1/workspaces/support_desk/tools/query_tickets", headers=ben, json={"arguments": {
            "metrics": [{"op": "count", "alias": "n"}], "group_by": ["card"]}})
        assert released.status_code == 200 and sorted(r["n"] for r in released.json()["rows"]) == [20, 20, 20]
        # Unlock: a table in a schema that wasn't shared is requested from the chat and added by the owner.
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("CREATE SCHEMA archive; CREATE TABLE archive.payouts (id int, team text, amount numeric, "
                         "contact_email text); INSERT INTO archive.payouts VALUES (1,'web',10,'a@x.io'),(2,'api',5,'b@x.io')")
        ws = "/v1/workspaces/support_desk"
        assert client.get(f"{ws}/unlockable", headers=ben).json()["tables"] == ["archive.payouts"]
        assert client.post(f"{ws}/tools/query_payouts", headers=ben, json={"arguments": {}}).status_code in (403, 404)
        asked = client.post(base, headers=ben, json={"table": "archive.payouts", "reason": "Refund questions"}).json()
        assert asked["status"] == "pending"
        assert client.post(f"{base}/{asked['id']}", headers=ana, json={"decision": "approved"}).json()["status"] == "approved"
        payouts = client.post(f"{ws}/tools/query_payouts", headers=ben, json={"arguments": {
            "metrics": [{"op": "sum", "column": "amount", "alias": "total"}]}})
        assert payouts.status_code == 200, payouts.text
        assert payouts.json()["rows"][0]["total"] == 15
        assert client.get(f"{ws}/unlockable", headers=ana).json()["tables"] == []
        assert "contact_email" in client.get(f"{ws}/access", headers=ana).json()["withheld_personal_columns"]["archive.payouts"]
        # A repeated question becomes a named tool in the workspace's Synapse server.
        saved = {"name": "Hours by team", "question": "Total hours by team", "tool": "query_tickets",
                 "arguments": {"metrics": [{"op": "sum", "column": "hours", "alias": "hours"}], "group_by": ["team"]}}
        assert client.post(f"{ws}/saved-tools", headers=ben, json=saved).status_code == 403  # owners only
        assert client.post(f"{ws}/saved-tools", headers=ana, json={**saved, "tool": "retrain"}).status_code == 422
        made = client.post(f"{ws}/saved-tools", headers=ana, json=saved)
        assert made.status_code == 200 and made.json()["slug"] == "hours_by_team", made.text
        rows = client.get(f"{ws}/saved/hours_by_team", headers=ben).json()["rows"]
        assert sorted(r["team"] for r in rows) == ["api", "billing", "web"]
        if os.environ.get("SYNAPSEIQ_SYNAPSE_BUILD", "1") == "1":
            for _ in range(240):
                server = client.get(f"{ws}/synapse-server", headers=ana).json()["server"]
                if server["status"] == "ready" and "hours_by_team" in server["tools"]:
                    break
                time.sleep(0.5)
            assert "hours_by_team" in server["tools"] and "query_payouts" in server["tools"], server
        with TestClient(create_app()) as restarted:  # same store: the source and membership come back
            for _ in range(40):
                if restarted.get("/ready").is_success:
                    break
                time.sleep(0.05)
            assert roles(restarted, ben, "support_desk") == ["analyst", "reader", "sql"]
            again = restarted.post("/v1/workspaces/support_desk/tools/query_tickets", headers=ben, json={"arguments": {
                "metrics": [{"op": "count", "alias": "n"}]}})
            assert again.status_code == 200 and again.json()["rows"][0]["n"] == 60
            assert restarted.delete("/v1/sources/support_desk", headers=ben).status_code == 404  # only the owner
            assert restarted.delete("/v1/sources/support_desk", headers=ana).status_code == 200
            assert roles(restarted, ana, "support_desk") is None
    finally:
        with psycopg.connect(SERVER, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


def wait_server(client, headers, previous=0):
    for _ in range(240):
        server = client.get("/v1/workspaces/support_desk/synapse-server", headers=headers).json()["server"]
        if server and server["status"] in ("ready", "failed", "unavailable") and server.get("builds", 0) > previous \
                or server and server["status"] in ("failed", "unavailable"):
            return server
        time.sleep(0.5)
    raise AssertionError("Synapse build did not finish")


def assert_synapse_server(client, headers, url):
    """Connecting builds a Synapse server with one tool per table; a rebuild (--discover) picks up a new table and
    the generated tool calls the governed backend."""
    import asyncio
    import importlib.util
    import shutil

    import psycopg
    if not shutil.which("npm"):
        pytest.skip("Synapse builds need Node.js")
    first = wait_server(client, headers)
    assert first["status"] == "ready", first
    assert first["tools"] == ["query_tickets", "run_readonly_sql", "glossary"] and "--discover" not in first["command"]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("CREATE TABLE refunds (id int, team text, amount numeric); INSERT INTO refunds VALUES (1,'web',5)")
    assert client.post("/v1/workspaces/support_desk/synapse-server", headers=headers).status_code == 200
    second = wait_server(client, headers, first["builds"])
    assert second["status"] == "ready" and "--discover" in second["command"], second
    assert second["added"] == ["query_refunds"] and second["removed"] == [], (second["tools"], second.get("error"))
    spec = importlib.util.spec_from_file_location("ws_server", second["path"])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []

    class Shim:  # the generated tool, run through the backend under the caller's token
        def post(self, url, headers=None, json=None, **_):
            calls.append(url)
            response = client.post(url.removeprefix(os.environ["ENDPOINT_BASE_URL"]), headers=headers_, json=json)
            response.json = response.json
            return response
    headers_ = headers
    module.requests = Shim()
    os.environ.setdefault("ENDPOINT_BASE_URL", "http://backend")
    result = asyncio.run(module.mcp.call_tool("query_refunds", {"arguments": {"metrics": [
        {"op": "sum", "column": "amount", "alias": "total"}]}}))
    assert '"total"' in str(result) and calls[0].endswith("/tools/query_refunds")


def test_access_explains_scope_and_withheld_columns(client):  # noqa: F811
    south = client.get(f"{BASE}/access", headers={"Authorization": "Bearer fixture-south"})
    assert south.status_code == 200, south.text
    body = south.json()
    assert body["row_scope"] == {"region": "South"} and "region = South" in body["summary"]
    assert body["limits"]["max_rows"] > 0 and isinstance(body["withheld_personal_columns"], dict)
