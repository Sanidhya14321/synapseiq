"""Publish or remove a sample dataset from the local fixture catalog."""
import argparse
import os
from urllib.parse import urlsplit
from uuid import uuid4

import httpx


OBJECTS = {"returns_nov": "curated", "vendor_feed": "landing_views"}


def backend_url():
    backend = os.environ.get("SYNAPSEIQ_BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
    endpoint = urlsplit(backend)
    if (endpoint.scheme != "http" or endpoint.hostname not in {"127.0.0.1", "localhost", "::1"}
            or endpoint.username or endpoint.password or endpoint.path or endpoint.query or endpoint.fragment):
        raise ValueError("SYNAPSEIQ_BACKEND_URL must point to a local HTTP fixture backend.")
    return backend


def change_catalog(action, name):
    backend = backend_url()
    schema = OBJECTS[name]
    event_id = str(uuid4())
    body = {
        "event_id": event_id, "workspace_id": "retail", "source_run_id": event_id,
        "correlation_id": event_id, "actor": "dev-notifier",
        "event_type": "dataset.published" if action == "publish" else "dataset.removed",
        "asset": {"kind": "dataset", "id": f"retail/datasets/retail/{schema}/{name}",
                  "schema": schema, "name": name},
    }
    with httpx.Client(timeout=10, trust_env=False) as http:
        response = http.post(f"{backend}/admin/refresh", json=body,
                             headers={"Authorization": "Bearer dev-notifier",
                                      "Idempotency-Key": event_id, "X-Correlation-ID": event_id})
        response.raise_for_status()
    return event_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("publish", "remove"))
    parser.add_argument("dataset", choices=tuple(OBJECTS), default="returns_nov", nargs="?")
    args = parser.parse_args()
    try:
        event_id = change_catalog(args.action, args.dataset)
    except ValueError as error:
        parser.error(str(error))
    print(f"{args.action} {args.dataset} in fixture retail, catalog event {event_id}")


if __name__ == "__main__":
    main()
