"""Deterministic, synthetic retail source and verification aggregates."""
import argparse
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

REGIONS = ("North", "South", "East", "West")
CATEGORIES = ("Electronics", "Clothing", "Home", "Sports")


def generate():
    rng = random.Random(57)
    regions = [dict(region_id=i, region_name=name, country="India") for i, name in enumerate(REGIONS, 1)]
    customers = [
        dict(customer_id=i, segment=("Consumer", "Business")[i % 2], city=("Delhi", "Bengaluru", "Kolkata", "Mumbai")[i % 4],
             signup_date=date(2025, 1, 1) + timedelta(days=i), email=f"customer{i}@example.invalid",
             phone=f"+1-202-555-{100+i:04d}", region=REGIONS[i % 4])
        for i in range(1, 81)
    ]
    orders, returns = [], []
    for i in range(1, 1201):
        month = 9 + (i - 1) // 400
        customer = rng.choice(customers)
        category = rng.choice(CATEGORIES)
        order_date = date(2026, month, rng.randrange(1, 29))
        amount = rng.randrange(10, 1000) if month < 11 else rng.randrange(250, 2200)
        orders.append(dict(order_id=i, customer_id=customer["customer_id"], order_date=order_date,
                           category=category, region=customer["region"], order_amount=float(amount)))
        probability = 0.04 + 0.14 * (category == "Electronics") + 0.09 * (amount >= 700)
        if rng.random() < probability:
            returns.append(dict(return_id=i, order_id=i, return_date=order_date + timedelta(days=rng.randrange(1, 5)),
                                reason=rng.choice(("Damaged", "Changed mind", "Wrong size")), refund_amount=float(amount),
                                region=customer["region"]))
    return dict(orders=orders, returns=returns, customers=customers, regions=regions)


def validate_retail(data):
    def index(rows, key):
        by_key = {row[key]: row for row in rows}
        if len(by_key) != len(rows) or None in by_key:
            raise ValueError(f"Expected a unique non-null retail key: {key}")
        return by_key

    orders = index(data["orders"], "order_id")
    customers = index(data["customers"], "customer_id")
    regions = index(data["regions"], "region_name")
    index(data["regions"], "region_id")
    index(data["returns"], "return_id")
    if any(customer["region"] not in regions for customer in customers.values()):
        raise ValueError("A customer references an unknown retail region")
    for order in orders.values():
        customer = customers.get(order["customer_id"])
        if customer is None or customer["region"] != order["region"]:
            raise ValueError("An order must match an existing customer and region")
    for returned in data["returns"]:
        order = orders.get(returned["order_id"])
        if order is None or order["region"] != returned["region"]:
            raise ValueError("A return must match an existing order and region")


def aggregates(data):
    validate_retail(data)
    refunded = {}
    for row in data["returns"]:
        order = row["order_id"]
        refunded[order] = refunded.get(order, 0) + row["refund_amount"]
    groups = {}
    for order in data["orders"]:
        key = f'{order["order_date"]:%Y-%m}/{order["category"]}/{order["region"]}'
        group = groups.setdefault(key, dict(orders=0, returns=0, order_amount=0, refund_amount=0))
        group["orders"] += 1
        group["order_amount"] += order["order_amount"]
        if order["order_id"] in refunded:
            group["returns"] += 1
            group["refund_amount"] += refunded[order["order_id"]]
    return {"counts": {name: len(rows) for name, rows in data.items()}, "order_month_category_region": groups}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    import pyarrow as pa
    import pyarrow.parquet as pq

    args.output.mkdir(parents=True, exist_ok=True)
    data = generate()
    for name, rows in data.items():
        pq.write_table(pa.Table.from_pylist(rows), args.output / f"{name}.parquet")
        with (args.output / f"{name}.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    pq.write_table(pa.Table.from_pylist([{"vendor_id": 1, "region": "South", "units": 10},
                                        {"vendor_id": 2, "region": "North", "units": 8}]),
                   args.output / "vendor_feed.parquet")
    (args.output / "aggregates.json").write_text(json.dumps(aggregates(data), sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
