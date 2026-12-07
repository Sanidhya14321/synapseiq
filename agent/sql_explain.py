"""Plain-English description of the SQL a governed answer actually ran.

Deterministic (sqlglot AST, no model call), so the explanation can't drift from the executed
statement. Unparseable SQL yields no explanation instead of a guess.
"""
from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

AGGREGATES = {exp.Sum: "total", exp.Avg: "average", exp.Count: "count", exp.Min: "minimum", exp.Max: "maximum"}


def _name(node) -> str:
    """Readable column name; time buckets read as "month of issued_on" rather than the truncation SQL."""
    while isinstance(node, (exp.Cast, exp.Alias, exp.Paren)):
        node = node.this
    if isinstance(node, (exp.TimestampTrunc, exp.DateTrunc, exp.TimeStrToTime)) and node.args.get("unit") is not None:
        return f"{node.args['unit'].name.lower()} of {_name(node.this)}"
    if isinstance(node, exp.Anonymous) and node.name.lower() in {"datetrunc", "synapseiq_trunc"} and len(node.expressions) == 2:
        first, second = node.expressions
        unit, column = (first, second) if isinstance(first, (exp.Var, exp.Column)) and not isinstance(second, exp.Literal) and first.name.lower() in {"day", "week", "month", "quarter", "year"} else (second, first)
        return f"{unit.name.lower()} of {_name(column)}"
    return node.sql()


def _measure(node) -> str:
    target = node.unalias() if isinstance(node, exp.Alias) else node
    for kind, word in AGGREGATES.items():
        if isinstance(target, kind):
            inner = target.this
            if isinstance(target, exp.Count) and (inner is None or isinstance(inner, exp.Star)):
                return "number of rows"
            distinct = "distinct " if isinstance(inner, exp.Distinct) else ""
            if isinstance(inner, exp.Distinct):
                inner = inner.expressions[0] if inner.expressions else inner
            return f"{word} of {distinct}{_name(inner)}"
    return _name(target)


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def explain_sql(sql: str) -> str | None:
    try:
        tree = parse_one(sql, read="tsql")
    except SqlglotError:
        return None
    # Backend SQL quotes every identifier ([region]); unquote for readability.
    tree = tree.transform(lambda n: exp.to_identifier(n.name) if isinstance(n, exp.Identifier) else n)
    select = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if select is None:
        return None
    tables = list(dict.fromkeys(".".join(p for p in (t.catalog, t.db, t.name) if p)
                                for t in tree.find_all(exp.Table) if t.name))
    parts = [f"Reads {_join(tables)}" if tables else "Reads the authorized data"]
    joins = select.args.get("joins") or []
    if joins:
        parts[0] += f" ({len(joins)} join{'s' if len(joins) > 1 else ''})"
    where = select.args.get("where")
    if where:
        parts.append(f"keeps rows where {_name(where.this)}")
    group = select.args.get("group")
    measures = [_measure(e) for e in select.expressions if e.find(*AGGREGATES)]
    if group:
        parts.append(f"groups by {_join([_name(g) for g in group.expressions])}")
    if measures:
        parts.append(f"computes the {_join(measures)}")
    elif not group:
        columns = [_name(e.unalias() if isinstance(e, exp.Alias) else e) for e in select.expressions]
        parts.append("returns " + ("all columns" if columns == ["*"] else _join(columns)))
    having = select.args.get("having")
    if having:
        parts.append(f"keeps groups where {_name(having.this)}")
    order = select.args.get("order")
    if order:
        keys = [f"{_name(o.this)} {'descending' if o.args.get('desc') else 'ascending'}" for o in order.expressions]
        parts.append(f"sorts by {_join(keys)}")
    limit = select.args.get("limit") or tree.find(exp.Limit)
    top = select.args.get("top") if "top" in select.args else None
    bound = (limit.expression if isinstance(limit, exp.Limit) else None) or (top.this if top is not None else None)
    if bound is not None:
        parts.append(f"returns at most {_name(bound)} rows")
    return ", ".join(parts) + "."


def explain_result(result: dict | None) -> list[str]:
    if not isinstance(result, dict):
        return []
    statements = result.get("sql_statements") or ([result["sql"]] if result.get("sql") else [])
    return [text for text in (explain_sql(s) for s in statements if isinstance(s, str)) if text]
