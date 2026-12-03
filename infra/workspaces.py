"""Derive the live Agent 2 workspace manifest from ARM outputs and operator price bounds."""
import argparse
import json
from pathlib import Path
import sys

DESCRIPTIONS = {
    "curated.orders": "One row per accepted order. Values are synthetic. Order amount is before refunds.",
    "curated.orders_nov": "Orders placed in November 2026, regardless of refund date.",
    "curated.returns": "One row per return. Refund amount reflects cash returned.",
    "curated.returns_nov": "Returns associated with November 2026 orders, including December refund dates.",
    "curated.customers": "Synthetic customer profile. Email and phone are classified and masked.",
    "curated.regions": "Region dimension using the names attached to orders and customers.",
    "curated.order_facts": "One row per order with per-order refund totals, net amount, customer segment and country.",
    "curated.return_facts": "One row per return event with refund, category, segment and country.",
    "curated.model_training": "Order-level training features and synthetic binary returned label.",
    "curated.order_reviews": "Append-only approved order review decisions.",
}


def manifest(config, dollar_rate, scan_bound, budget):
    default_minutes = {"batch_score": 6, "rescore": 6, "drift": 5, "train": 10, "retrain": 10}
    operations = {}
    for name, minutes in default_minutes.items():
        operations[name] = {
            "kind": "function", "target": name, "roles": ["operator"],
            "cost_usd": round(5 * minutes / 60 * dollar_rate, 6), "seconds": minutes * 60,
            "parameters": {} if name in ("train", "retrain") else {"table_ref": "dataset", "model_id": "model"},
            "cost_inputs": {"max_nodes": 5, "node_hour_usd": dollar_rate, "assumed_minutes": minutes},
        }
    for name in ("ingest_returns", "remove_returns"):
        operations[name] = {"kind": "function", "target": name, "roles": ["operator"],
                            "cost_usd": scan_bound, "seconds": 180, "parameters": {}}
    operations["write_back"] = {
        "kind": "writeback", "target": "write_back", "roles": ["operator"], "seconds": 30,
        "cost_usd": scan_bound,
        "parameters": {
            "order_id": {"type": "integer", "minimum": 1, "maximum": 2**63 - 1},
            "region": {"type": "string", "enum": ["North", "South", "East", "West"]},
            "decision": {"type": "string", "enum": ["reviewed", "hold", "release"]},
        },
    }
    operations["author_pipeline"] = {
        "kind": "pipeline_author", "target": "author_pipeline", "roles": ["operator"], "seconds": 90,
        "cost_usd": scan_bound,
        "parameters": {
            "template": {"type": "string", "const": "daily_retail_refresh"},
            "hour_utc": {"type": "integer", "minimum": 0, "maximum": 23},
            "minute_utc": {"type": "integer", "minimum": 0, "maximum": 59},
            "action": {"type": "string", "enum": ["validate", "publish", "enable"]},
        },
    }
    scopes = {name: "region" for name in (*DESCRIPTIONS, "curated.vendor_feed") }
    return {config["workspaceId"]: {
        "database": config["sqlDatabase"],
        "sql_host": config["sqlHost"],
        "dev_endpoint": f"https://{config['workspaceName']}.dev.azuresynapse.net",
        "spark_pool": config["sparkPool"],
        "sql_targets": [{"endpoint": config["sqlHost"], "database": config["sqlDatabase"], "kind": "serverless"}],
        "function_url": config["notifierUrl"],
        "function_audience": config["executionAudience"],
        "allowed_schemas": ["curated", "copilot_views", "copilot_outputs"],
        "classified_public_schemas": ["curated", "copilot_views", "copilot_outputs"],
        "pii": {"curated.customers": ["email", "phone"]},
        "row_scope_columns": scopes,
        "max_rows": 1000,
        "descriptions": DESCRIPTIONS,
        "default_scan_estimate_usd": scan_bound,
        "max_query_cost_usd": budget,
        "budget_per_action_usd": budget,
        "operations": operations,
        "spark_operations": ["train", "retrain", "rescore"],
        "pipeline_operations": ["ingest_returns", "remove_returns"],
        "pipeline_authoring_operations": ["author_pipeline"],
        "writeback_operations": ["write_back"],
    }}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--outputs", type=Path, default=Path("infra/.outputs.json"))
    parser.add_argument("--spark-node-hour-usd", type=float, required=True)
    parser.add_argument("--query-scan-bound-usd", type=float, required=True)
    parser.add_argument("--budget-usd", type=float, required=True)
    args = parser.parse_args()
    values = (args.spark_node_hour_usd, args.query_scan_bound_usd, args.budget_usd)
    if not all(0 <= value < float("inf") for value in values) or not args.budget_usd:
        parser.error("Prices and bounds must be finite, and the budget must be positive")
    config = {key: value["value"] for key, value in json.loads(args.outputs.read_text()).items()}
    json.dump(manifest(config, *values), sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
