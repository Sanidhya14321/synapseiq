"""Self-serve sign-up: owner election, domain limits, sessions, logout and abuse limits."""
import time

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
