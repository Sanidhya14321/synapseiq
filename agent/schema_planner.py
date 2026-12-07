"""Schema-driven planning for any connected database, without a language model.

The deterministic planner's phrase rules know the retail demo. A newly connected warehouse has other tables, so
this fallback reads the caller's own typed query tools instead: table names, groupable and summable columns,
date columns for trends, and profiled values for filters. It only emits arguments its tool schema validates.

  "Total amount by status"            -> query_invoices  sum(amount) group by status
  "How many customers per country"    -> query_customers count       group by country
  "Monthly revenue" (amount column)   -> query_invoices  sum(amount) time_grain issued_on/month
  "Average amount for paid invoices"  -> query_invoices  avg(amount) where status = 'paid'
  "Top 5 customers by amount"         -> ordered and limited
"""
from __future__ import annotations

import re

from jsonschema import Draft202012Validator

GRAINS = {"daily": "day", "day": "day", "weekly": "week", "week": "week", "monthly": "month", "month": "month",
          "quarterly": "quarter", "quarter": "quarter", "yearly": "year", "annual": "year", "year": "year"}
MEASURE_WORDS = {"revenue": ("amount", "total", "revenue", "price", "value", "sales"),
                 "sales": ("amount", "total", "sales", "revenue", "price"), "spend": ("amount", "cost", "spend", "total"),
                 "cost": ("cost", "amount", "spend"), "value": ("value", "amount", "total")}


def words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "


def singular(word: str) -> str:
    return word[:-3] + "y" if word.endswith("ies") else word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def mentions(text: str, column: str) -> bool:
    phrase = column.replace("_", " ")
    return f" {phrase} " in text or f" {phrase}s " in text or (len(phrase) > 3 and f" {singular(phrase)} " in text)


def shape(tool: dict) -> dict:
    props = tool["inputSchema"].get("properties", {})
    dims = props.get("group_by", {}).get("items", {}).get("enum", [])
    numeric, values = [], {}
    for option in props.get("metrics", {}).get("items", {}).get("oneOf", []):
        fields = option.get("properties", {})
        if "sum" in fields.get("op", {}).get("enum", []) and fields.get("column", {}).get("const"):
            numeric.append(fields["column"]["const"])
    for option in props.get("filters", {}).get("items", {}).get("oneOf", []):
        fields = option.get("properties", {})
        column = fields.get("column", {}).get("const")
        if column and fields.get("op", {}).get("enum") and fields.get("value", {}).get("enum"):
            values[column] = fields["value"]["enum"]
    meta = tool.get("_meta") or tool.get("meta") or {}
    for column, listed in (meta.get("column_values") or {}).items():
        values.setdefault(column, listed)
    dates = props.get("time_grain", {}).get("properties", {}).get("column", {}).get("enum", [])
    return {"dims": dims, "numeric": numeric, "values": values, "dates": dates}


def pick_tool(text: str, tools: list[dict]) -> dict | None:
    typed = [tool for tool in tools if tool["name"].startswith("query_") and tool.get("inputSchema", {}).get("properties")]
    best, score = None, 0
    for tool in typed:
        table = tool["name"].removeprefix("query_")
        info = shape(tool)
        points = 3 * (f" {table.replace('_', ' ')} " in text or f" {singular(table).replace('_', ' ')} " in text)
        points += sum(mentions(text, column) for column in set(info["dims"]) | set(info["numeric"]))
        points += sum(any(f" {str(v).lower()} " in text for v in vals) for vals in info["values"].values())
        points += any(f" {word} " in text and any(h in c for h in hints for c in info["numeric"])
                      for word, hints in MEASURE_WORDS.items())
        points += bool(info["dates"]) and any(w in GRAINS for w in re.findall(r"[a-z]+", text))
        if points > score:
            best, score = tool, points
    return best


def schema_plan(question: str, tools: list[dict]):
    """Plan arguments for the best-matching typed query tool, or None when nothing in the schema matches."""
    text = words(question)
    tool = pick_tool(text, tools)
    if tool is None:
        return None
    info = shape(tool)
    numeric = info["numeric"]
    measure = next((c for c in numeric if mentions(text, c)), None)
    if measure is None:
        for word, hints in MEASURE_WORDS.items():
            if f" {word} " in text:
                measure = next((c for hint in hints for c in numeric if hint in c), None)
                if measure:
                    break
    if re.search(r" (how many|number of|count) ", text) or measure is None:
        op = "count_distinct" if " distinct " in text and measure else "count"
    else:
        op = ("avg" if re.search(r" (average|avg|mean) ", text) else "max" if re.search(r" (max|maximum|highest|largest) ", text)
              else "min" if re.search(r" (min|minimum|lowest|smallest) ", text) else "sum")
    metric = {"op": op, "alias": f"{op}_{measure}" if measure and op != "count" else "count"}
    if op != "count":
        metric["column"] = measure
    args: dict = {"metrics": [metric]}
    after = re.split(r" (?:by|per|across|for each) ", text, maxsplit=1)
    tail = after[1] if len(after) > 1 else ""
    group = [c for c in info["dims"] if c != measure and mentions(f" {tail} ", c) and c not in info["dates"]]
    grain = next((GRAINS[w] for w in re.findall(r"[a-z]+", text) if w in GRAINS), None)
    if grain and info["dates"]:
        column = next((c for c in info["dates"] if mentions(text, c)), info["dates"][0])
        args["time_grain"] = {"column": column, "grain": grain}
    if group:
        args["group_by"] = group[:3]
    filters = []
    for column, listed in info["values"].items():
        hit = next((v for v in listed if isinstance(v, str) and f" {v.lower()} " in text and column not in group), None)
        if hit is not None:
            filters.append({"column": column, "op": "eq", "value": hit})
    if filters:
        args["filters"] = filters[:4]
    top = re.search(r" (?:top|best|largest|biggest) (\d{1,3}) ", text)
    if top and (group or args.get("time_grain")):
        args["order_by"] = [{"column": metric["alias"], "direction": "desc"}]
        args["limit"] = int(top[1])
    if not (group or args.get("time_grain") or filters or measure or re.search(r" (how many|number of|count|total) ", text)):
        return None
    validator = Draft202012Validator(tool["inputSchema"])
    if not validator.is_valid(args):
        args.pop("filters", None)
        if not validator.is_valid(args):
            return None
    return tool["name"], args
