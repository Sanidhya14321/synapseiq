"""Rebuild the versioned synthetic references from Agent 1's published retail fixture."""
import argparse
import json
import sqlite3
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CASES = [
    ("single", "How many orders were placed across the entire period?", "SELECT COUNT(order_id) AS n FROM curated.orders"),
    ("single", "How many orders were placed in November 2026?", "SELECT COUNT(order_id) AS n FROM curated.orders WHERE order_date >= '2026-11-01' AND order_date < '2026-12-01'"),
    ("single", "Count the October orders from the South.", "SELECT COUNT(order_id) AS n FROM curated.orders WHERE region = 'South' AND order_date < '2026-11-01'"),
    ("single", "Show the total order amount in each product category.", "SELECT category, SUM(order_amount) AS amount FROM curated.orders GROUP BY category"),
    ("single", "What is the largest order amount in Home?", "SELECT MAX(order_amount) AS amount FROM curated.orders WHERE category = 'Home'"),
    ("single", "Count returns by reason.", "SELECT reason, COUNT(return_id) AS n FROM curated.returns GROUP BY reason"),
    ("single", "Give the average refund amount for Damage.", "SELECT AVG(refund_amount) AS amount FROM curated.returns WHERE reason = 'Damage'"),
    ("single", "Show the number of November orders by region.", "SELECT region, COUNT(order_id) AS n FROM curated.orders WHERE order_date >= '2026-11-01' GROUP BY region"),
    ("join", "Count returned orders by their product category.", "SELECT o.category, COUNT(DISTINCT o.order_id) AS n FROM curated.orders o JOIN curated.returns r ON o.order_id = r.order_id GROUP BY o.category"),
    ("join", "How much has been refunded to each customer segment?", "SELECT c.segment, SUM(r.refund_amount) AS amount FROM curated.returns r JOIN curated.orders o ON r.order_id = o.order_id JOIN curated.customers c ON o.customer_id = c.customer_id GROUP BY c.segment"),
    ("join", "List each order ID with its matching customer segment.", "SELECT o.order_id, c.segment FROM curated.orders o JOIN curated.customers c ON c.customer_id = o.customer_id"),
    ("join", "Give gross order amount by customer segment.", "SELECT c.segment, SUM(o.order_amount) AS amount FROM curated.orders o JOIN curated.customers c ON c.customer_id = o.customer_id GROUP BY c.segment"),
    ("join", "How many orders in each country are recorded?", "SELECT r.country, COUNT(o.order_id) AS n FROM curated.orders o JOIN curated.regions r ON o.region = r.region_name GROUP BY r.country"),
    ("join", "Show the order IDs associated with Damage returns.", "SELECT o.order_id FROM curated.orders o JOIN curated.returns r ON o.order_id = r.order_id WHERE r.reason = 'Damage'"),
    ("join", "Show the total refunded amount by order region.", "SELECT o.region, SUM(r.refund_amount) AS amount FROM curated.orders o JOIN curated.returns r ON r.order_id = o.order_id GROUP BY o.region"),
    ("join", "Count returns from Business customers.", "SELECT COUNT(r.return_id) AS n FROM curated.returns r JOIN curated.orders o ON r.order_id = o.order_id JOIN curated.customers c ON o.customer_id = c.customer_id WHERE c.segment = 'Business'"),
    ("business", "What was aggregate net revenue by region?", "SELECT region, SUM(net_amount) AS net_revenue FROM curated.order_facts GROUP BY region"),
    ("business", "Group earnings after refunds by region.", "SELECT region, SUM(net_amount) AS net_revenue FROM curated.order_facts GROUP BY region"),
    ("business", "Show each region's net sales after returns.", "SELECT region, SUM(net_amount) AS net_revenue FROM curated.order_facts GROUP BY region"),
    ("business", "What is net revenue by customer segment?", "SELECT segment, SUM(net_amount) AS net_revenue FROM curated.order_facts GROUP BY segment"),
    ("business", "What is the total net revenue across the dataset?", "SELECT SUM(net_amount) AS net_revenue FROM curated.order_facts"),
    ("business", "Give the return rate by product category.", "SELECT category, AVG(CAST(returned_flag AS DECIMAL(18,4))) AS rate FROM curated.order_facts GROUP BY category"),
    ("business", "What was gross revenue from South orders?", "SELECT SUM(order_amount) AS gross_revenue FROM curated.orders WHERE region = 'South'"),
    ("business", "What was the November refund total for Electronics orders?", "SELECT SUM(refund_amount) AS refunds FROM curated.order_facts WHERE category = 'Electronics' AND order_date >= '2026-11-01'"),
]
ML_INPUTS = [
    ("Electronics", "South", 125, "Estimate the return risk for a South Electronics order of amount 125."),
    ("Electronics", "South", 300, "Predict return risk for Electronics in South with order amount 300."),
    ("Electronics", "North", 240, "What is the return probability for a North Electronics order of amount 240?"),
    ("Home", "West", 160, "Score return risk for an order of amount 160 in Home and West."),
    ("Home", "South", 90, "Estimate return risk for a Home order in South, order amount 90."),
    ("Electronics", "West", 180, "Predict return risk for Electronics West order amount 180."),
    ("Home", "North", 110, "What is the return probability for a North Home order, amount 110?"),
    ("Electronics", "South", 225, "Score return risk for a South Electronics order with order amount 225."),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--azure-seed", action="store_true")
    args = parser.parse_args()
    if args.azure_seed:
        from synapse.retail import generate
        fixture = generate()
    else:
        fixture = json.loads((ROOT / "eval/fixtures/retail_seed.json").read_text())
    db = sqlite3.connect(":memory:")
    db.execute("ATTACH DATABASE ':memory:' AS curated")
    for table, rows in fixture.items():
        cols = list(rows[0])
        db.execute(f"CREATE TABLE curated.{table} ({', '.join(cols)})")
        db.executemany(f"INSERT INTO curated.{table} VALUES ({', '.join('?' for _ in cols)})",
                       [tuple(row[name].isoformat() if isinstance(row[name], date) else row[name] for name in cols) for row in rows])
    db.execute("""CREATE VIEW curated.order_facts AS SELECT o.*, c.segment,
        CASE WHEN rr.refund_amount IS NULL THEN 0 ELSE 1 END AS returned_flag,
        COALESCE(rr.refund_amount, 0) AS refund_amount,
        o.order_amount - COALESCE(rr.refund_amount, 0) AS net_amount
        FROM orders o JOIN customers c ON o.customer_id = c.customer_id
        LEFT JOIN (SELECT order_id, SUM(refund_amount) AS refund_amount FROM returns GROUP BY order_id) rr
        ON rr.order_id = o.order_id""")
    cases = []
    for i, (tier, question, sql) in enumerate(CASES, 1):
        if args.azure_seed:
            question = question.replace("Damage", "Damaged")
            sql = sql.replace("'Damage'", "'Damaged'")
        if i == 3:
            sql = sql.replace("order_date < '2026-11-01'", "order_date >= '2026-10-01' AND order_date < '2026-11-01'")
        if i in (11, 14):
            question = question.replace("List each order ID", "List the first ten order IDs").replace("Show the order IDs", "Show the first ten order IDs") + " Sort by order ID."
            sql += " ORDER BY o.order_id LIMIT 10"
        expected = db.execute(sql).fetchall()
        tsql = sql.replace("SELECT ", "SELECT TOP 10 ", 1).replace(" LIMIT 10", "") if i in (11, 14) else sql
        cases.append({"id": f"gold-{i:02}", "tier": tier, "question": question,
                      "reference_sql": tsql, "expected": expected})
    for i, (category, region, amount, question) in enumerate(ML_INPUTS, len(cases) + 1):
        cases.append({"id": f"gold-{i:02}", "tier": "ml", "question": question,
                      "reference_model": {"tool": "predict_return_risk", "arguments": {
                          "rows": [{"category": category, "region": region, "order_amount": amount}]}},
                      "expected": ([{"return_probability": round(min(0.99, max(0.01, amount / 500)), 4)}]
                                   if not args.azure_seed else "match direct scoring of the registered model version")})
    (ROOT / "eval" / ("azure_golden_set.json" if args.azure_seed else "golden_set.json")).write_text(json.dumps({
        "version": "azure-retail-2026-11-v1" if args.azure_seed else "retail-2026-11-v1", "tolerance": 0.0001, "cases": cases,
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
