"""Build a SynapseIQ catalog from real retail transactions (UCI Online Retail II).

Source: https://archive.ics.uci.edu/dataset/502/online+retail+ii (CC BY 4.0). Real UK online-retail
invoices from 2009-2011, including real cancellations (invoices prefixed "C"). This script maps them onto
the governed retail schema so the whole local stack (backend, Synapse connector, agent, Curator, web UI)
runs on real records instead of the synthetic fixture rows. No Azure account is needed.

  make real-data                      # downloads, converts and builds .synapseiq/real/{catalog,workspaces}.json
  make real-data-dev                  # local stack on that data (ports 8230-8232)
  make real-data-check                # asks questions and compares answers with ground truth
  python automation/real_data.py [retail_2011.csv] .synapseiq/real/catalog.json [--start 2011-09-01 --end 2011-12-01]
  SYNAPSEIQ_FIXTURE_CATALOG=.synapseiq/real/catalog.json \
  SYNAPSEIQ_WORKSPACES_FILE=.synapseiq/real/workspaces.json make dev

The CSV is the "Year 2010-2011" sheet exported with its header row
(Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country).

What is real and what is derived (also written into each dataset description):
  real     invoice ids, customer ids, dates, countries, amounts, cancellations and their refund values
  derived  region (country grouping), category (description keywords), segment (customer's order size),
           return -> order link (latest earlier order by the same customer with the same stock code),
           signup_date (customer's first invoice in the file). The source has no e-mail, city or reason
           columns: e-mail stays null (still PII-governed), city is the country, reason is derived from the
           cancelled stock code.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "mcp_server/fixtures/catalog.json"
WORKSPACES = ROOT / "mcp_server/fixtures/workspaces.json"
# The fixture manifest caps plan estimates at 1,000 rows to demonstrate scan_too_large on 12-row tables.
# Real tables need a ceiling sized to the data: an orders x returns join is ~6M estimated rows unindexed.
REAL_SCAN_CEILING = 50_000_000

NORTH = {"United Kingdom", "EIRE", "Germany", "Netherlands", "Belgium", "Denmark", "Sweden", "Norway",
         "Finland", "Iceland", "Poland", "Lithuania", "Austria", "Czech Republic", "Channel Islands"}
SOUTH = {"France", "Spain", "Portugal", "Italy", "Greece", "Cyprus", "Malta", "Switzerland"}
REGIONS = [(1, "North", "Northern Europe (incl. United Kingdom)", "North"),
           (2, "South", "Southern Europe", "South"),
           (3, "International", "Outside Europe", "International")]
CATEGORIES = [("Christmas", ("CHRISTMAS", "XMAS", "ADVENT")),
              ("Kitchen", ("MUG", "CUP", "PLATE", "BOWL", "TEA", "CAKE", "BAKING", "LUNCH", "JAR", "SPOON")),
              ("Bags", ("BAG", "PURSE", "TOTE")),
              ("Lighting", ("LIGHT", "CANDLE", "LANTERN", "HOLDER")),
              ("Stationery", ("CARD", "PAPER", "NOTEBOOK", "WRAP", "PENCIL", "STICKER")),
              ("Home", ("HEART", "SIGN", "FRAME", "CUSHION", "CLOCK", "DOORMAT", "BOX", "HOOK"))]
ADJUSTMENTS = {"D": "Discount", "M": "Manual adjustment", "POST": "Postage", "CRUK": "Commission",
               "BANK CHARGES": "Bank charges", "AMAZONFEE": "Marketplace fee"}


SOURCE_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"


def download(directory: Path) -> Path:
    """Fetch the public zip and export its 2010-2011 sheet to CSV (needs openpyxl: `uv run --with openpyxl`)."""
    target = directory / "retail_2011.csv"
    if target.exists():
        return target
    import openpyxl

    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / "online_retail_ii.zip"
    urllib.request.urlretrieve(SOURCE_URL, archive)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extract("online_retail_II.xlsx", directory)
    sheet = openpyxl.load_workbook(directory / "online_retail_II.xlsx", read_only=True)["Year 2010-2011"]
    with (directory / "retail_2011.part").open("w", newline="") as handle:
        csv.writer(handle).writerows(sheet.iter_rows(values_only=True))
    (directory / "retail_2011.part").rename(target)
    return target


def region(country: str) -> str:
    return "North" if country in NORTH else "South" if country in SOUTH else "International"


def category(description: str) -> str:
    text = (description or "").upper()
    return next((name for name, words in CATEGORIES if any(word in text for word in words)), "Other")


def load(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if not row["Customer ID"] or not row["Invoice"]:
                continue
            try:
                yield {"invoice": row["Invoice"], "stock": row["StockCode"], "description": row["Description"],
                       "quantity": int(float(row["Quantity"])), "price": float(row["Price"]),
                       "at": datetime.fromisoformat(row["InvoiceDate"]), "customer": int(float(row["Customer ID"])),
                       "country": row["Country"]}
            except ValueError:
                continue


def build(source: Path, start: str, end: str) -> dict:
    lines = sorted(load(source), key=lambda line: line["at"])
    first_seen: dict[int, str] = {}
    for line in lines:
        first_seen.setdefault(line["customer"], line["at"].date().isoformat())
    lo, hi = datetime.fromisoformat(start), datetime.fromisoformat(end)
    window = [line for line in lines if lo <= line["at"] < hi]

    orders: dict[int, dict] = {}
    by_category: dict[int, dict] = defaultdict(lambda: defaultdict(float))
    stock_orders: dict[tuple, list] = defaultdict(list)  # (customer, stock) -> [order ids in time order]
    returns: dict[tuple, dict] = {}
    for line in window:
        value = line["quantity"] * line["price"]
        if not line["invoice"].startswith("C"):
            if line["quantity"] <= 0 or line["price"] <= 0 or not line["invoice"].isdigit():
                continue
            order_id = int(line["invoice"])
            order = orders.setdefault(order_id, {"customer": line["customer"], "date": line["at"].date().isoformat(),
                                                 "region": region(line["country"]), "country": line["country"],
                                                 "amount": 0.0})
            order["amount"] += value
            by_category[order_id][category(line["description"])] += value
            if not stock_orders[(line["customer"], line["stock"])][-1:] == [order_id]:
                stock_orders[(line["customer"], line["stock"])].append(order_id)
            continue
        candidates = stock_orders.get((line["customer"], line["stock"]))
        if not candidates or value >= 0:
            continue  # adjustments without an original order in the window are left out
        order_id = candidates[-1]
        key = (line["invoice"], order_id)
        item = returns.setdefault(key, {"order_id": order_id, "date": line["at"].date().isoformat(),
                                        "refund": 0.0, "reason": ADJUSTMENTS.get(line["stock"], "Customer cancellation")})
        item["refund"] += -value

    order_rows, customer_ids = [], set()
    for order_id, order in sorted(orders.items()):
        top = max(by_category[order_id].items(), key=lambda pair: pair[1])[0]
        order["category"] = top
        order_rows.append([order_id, order["customer"], order["date"], top, order["region"], round(order["amount"], 2)])
        customer_ids.add(order["customer"])
    return_rows = []
    for index, ((invoice, order_id), item) in enumerate(sorted(returns.items()), start=1):
        refund = round(min(item["refund"], orders[order_id]["amount"]), 2)
        if refund <= 0:
            continue
        return_rows.append([int(invoice[1:]) * 100 + index % 100, order_id, item["date"], item["reason"], refund,
                            orders[order_id]["region"]])

    totals = defaultdict(list)
    for row in order_rows:
        totals[row[1]].append(row[5])
    countries = {order["customer"]: order["country"] for order in orders.values()}
    customer_rows = []
    for customer in sorted(customer_ids):
        average = sum(totals[customer]) / len(totals[customer])
        customer_rows.append([customer, "Wholesale" if average >= 500 else "Retail", countries[customer],
                              first_seen[customer], None, region(countries[customer])])

    refunds = defaultdict(float)
    counts = defaultdict(int)
    for row in return_rows:
        refunds[row[1]] += row[4]
        counts[row[1]] += 1
    segments = {row[0]: row[1] for row in customer_rows}
    training = [[*row, segments[row[1]], counts[row[0]], int(counts[row[0]] > 0), round(refunds[row[0]], 2),
                 round(row[5] - refunds[row[0]], 2)] for row in order_rows]
    return {"orders": order_rows, "returns": return_rows, "customers": customer_rows,
            "regions": [list(row) for row in REGIONS], "training": training}


def catalog(data: dict, start: str, end: str, template: Path = TEMPLATE) -> dict:
    result = copy.deepcopy(json.loads(template.read_text()))
    note = (f"Real UCI Online Retail II records ({start} to {end}, CC BY 4.0); "
            "region, category, segment and return links are derived, see automation/real_data.py.")
    last_month = max(row[2] for row in data["orders"])[:7]
    replace = {
        "curated.orders": data["orders"],
        "curated.returns": data["returns"],
        "curated.customers": data["customers"],
        "curated.regions": data["regions"],
        "curated.model_training": data["training"],
        "curated.orders_nov": [row for row in data["orders"] if row[2].startswith(last_month)],
    }
    order_by_id = {row[0]: row for row in data["orders"]}
    replace["curated.returns_nov"] = [[*row, order_by_id[row[1]][3], order_by_id[row[1]][5]]
                                      for row in data["returns"] if row[2].startswith(last_month)]
    for dataset in result["retail"]["datasets"]:
        key = f"{dataset['schema']}.{dataset['name']}"
        if key in replace:
            dataset["rows"] = replace[key]
            dataset["description"] = f"{dataset.get('description', key)}. {note}"
    for model in result["retail"]["models"]:
        model["description"] = model["description"].replace("Synthetic", "Local stub") + " Scores real orders."
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("csv", type=Path, nargs="?", help="exported CSV; omit to download the public source")
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", default="2011-09-01")
    parser.add_argument("--end", default="2011-12-01")
    args = parser.parse_args()
    data = build(args.csv or download(args.output.parent / "source"), args.start, args.end)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(catalog(data, args.start, args.end)))
    workspaces = json.loads(WORKSPACES.read_text())
    for config in workspaces.values():
        if isinstance(config, dict) and "max_scan_rows" in config:
            config["max_scan_rows"] = REAL_SCAN_CEILING
    (args.output.parent / "workspaces.json").write_text(json.dumps(workspaces, indent=2))
    print(json.dumps({key: len(value) for key, value in data.items()}))


if __name__ == "__main__":
    main()
