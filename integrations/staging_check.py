"""Verify configured channel endpoints using caller-supplied staging token files."""

import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx


def bearer(path):
    token = Path(path).read_text().strip()
    if not token or any(character.isspace() for character in token):
        raise ValueError("A token file must contain a single bearer token.")
    return {"Authorization": "Bearer " + token}


def endpoint(host, route):
    origin = urlsplit(host)
    if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
            or origin.query or origin.fragment or origin.path not in {"", "/"}):
        raise ValueError("Use the staging chat HTTPS origin.")
    return host.rstrip("/") + route


def checked_json(response, status=200):
    if response.status_code != status:
        raise ValueError(f"Expected HTTP {status}, received {response.status_code}.")
    return response.json()


def service_now(client, options):
    url = endpoint(options.host, "/api/servicenow/decision")
    body = {"sys_id": options.sys_id}
    wrong = client.post(url, headers=bearer(options.ineligible_token_file), json=body)
    if wrong.status_code != 403:
        raise ValueError(f"Expected HTTP 403 for the other actor, received {wrong.status_code}.")
    headers = bearer(options.approver_token_file)
    first, retry = (checked_json(client.post(url, headers=headers, json=body)) for _ in range(2))
    expected = {
        "approval_id": options.approval_id, "correlation_id": options.correlation_id, "status": options.decision
    }
    if any(first.get(key) != value or retry.get(key) != value for key, value in expected.items()):
        raise ValueError("Decision, approval identity or correlation differed from the staging request.")
    if first.get("workspace_id") != retry.get("workspace_id"):
        raise ValueError("The workspace changed on replay.")
    return {**expected, "workspace_id": first["workspace_id"]}


def power_bi(client, options):
    url = endpoint(options.host, f"/api/channels/powerbi/{options.publication_id}")
    body = {"workspace_id": options.workspace, "template": options.template, "title": options.title,
            "correlation_id": options.correlation_id}
    headers = bearer(options.delivery_token_file)
    first, retry = (checked_json(client.post(url, headers=headers, json=body)) for _ in range(2))
    expected = {"workspace_id": options.workspace, "correlation_id": options.correlation_id,
                "publication_id": str(options.publication_id)}
    if any(first.get(key) != value or retry.get(key) != value for key, value in expected.items()):
        raise ValueError("Publication identity, workspace or correlation differed from the staging request.")
    if first.get("actor") != retry.get("actor") or not retry.get("report_id"):
        raise ValueError("Publication remains unconfirmed or the delivery actor changed. Rerun with the same ID.")
    if first.get("report_id") and first["report_id"] != retry["report_id"]:
        raise ValueError("The report ID changed on replay.")
    return {**expected, "report_id": retry["report_id"], "status": retry["status"]}


def teams(client, options):
    url = endpoint(options.host, "/api/teams/messages")
    response = client.post(url, json={"type": "message", "channelId": "msteams"})
    if response.status_code != 401:
        raise ValueError(f"Expected the Teams SDK to reject an unauthenticated activity with 401, got {response.status_code}.")
    return {"status": "connector_registered", "unauthenticated_activity": response.status_code}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("SYNAPSEIQ_STAGING_CHAT_ORIGIN"), required=not bool(
        os.getenv("SYNAPSEIQ_STAGING_CHAT_ORIGIN")))
    commands = parser.add_subparsers(dest="channel", required=True)
    commands.add_parser("teams").set_defaults(check=teams)
    service = commands.add_parser("servicenow")
    for name in ("sys-id", "approval-id", "correlation-id", "approver-token-file", "ineligible-token-file"):
        service.add_argument(f"--{name}", required=True)
    service.add_argument("--decision", choices=("approved", "declined"), required=True)
    service.set_defaults(check=service_now)
    report = commands.add_parser("powerbi")
    report.add_argument("--publication-id", type=UUID, required=True)
    for name in ("workspace", "template", "title", "correlation-id", "delivery-token-file"):
        report.add_argument(f"--{name}", required=True)
    report.set_defaults(check=power_bi)
    options = parser.parse_args()
    try:
        with httpx.Client(timeout=35, trust_env=False) as client:
            print(json.dumps(options.check(client, options), sort_keys=True))
    except (OSError, ValueError, httpx.HTTPError) as exc:
        parser.exit(1, f"Channel check failed ({type(exc).__name__}): "
                    f"{exc if type(exc) is ValueError else 'check access and connectivity.'}\n")


if __name__ == "__main__":
    main()
