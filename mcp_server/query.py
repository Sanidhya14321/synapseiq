"""Compilation and independent SQL policy for read queries."""
from dataclasses import dataclass
import difflib
import re

import sqlglot
from sqlglot import exp

from backend.auth import PolicyError, require
from mcp_server.catalog import sql_name


NUMERIC_METRICS = {"count", "count_distinct", "sum", "min", "max", "avg"}
AST_NAMES = frozenset("""
Select From Table TableAlias Identifier Column Alias Join Where Group Having Order Ordered Limit
Literal Neg Null Boolean Star EQ NEQ GT GTE LT LTE And Or Not In Between Is Like
Paren Add Sub Mul Div Mod Distinct Count Sum Min Max Avg
""".split())
COMPARISONS = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}
TIME_GRAINS = ("day", "week", "month", "quarter", "year")


@dataclass
class Query:
    sql: str
    params: tuple
    datasets: list[dict]
    limit: int


def quoted(name):
    require(sql_name(name), 422, "invalid_column", "Invalid SQL identifier.")
    return f"[{name}]"


def public_columns(dataset):
    return {column["name"]: column["type"] for column in dataset["columns"] if not column["pii"]}


def value_schema(kind):
    if kind == "date":
        return {"type": "string", "format": "date", "maxLength": 10}
    if kind == "datetime":
        return {"type": "string", "format": "date-time", "maxLength": 40}
    if kind == "string":
        return {"type": "string", "maxLength": 512}
    if kind == "boolean":
        return {"type": "boolean"}
    return {"type": kind, "minimum": -1e12, "maximum": 1e12}


def obj(props=None, required=()):
    return {"type": "object", "properties": props or {}, "required": list(required), "additionalProperties": False}


def array(items, max_items, min_items=0):
    return {"type": "array", "items": items, "maxItems": max_items, "minItems": min_items}


def choice(values):
    return {"type": "string", "enum": sorted(values)} if values else {"not": {}}


def query_schema(dataset, maximum):
    columns = public_columns(dataset)
    filters = []
    for column, kind in columns.items():
        val = value_schema(kind)
        base = {"column": {"const": column}}
        filters.extend([
            obj({**base, "op": choice(COMPARISONS), "value": val}, ("column", "op", "value")),
            obj({**base, "op": {"const": "in"}, "value": array(val, 50, 1)}, ("column", "op", "value")),
            obj({**base, "op": choice({"is_null", "is_not_null"})}, ("column", "op")),
        ])
    output_alias = {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]{0,63}$"}
    metrics = [obj({"op": {"const": "count"}, "alias": output_alias}, ("op",))]
    for column, kind in columns.items():
        ops = (NUMERIC_METRICS if kind in {"integer", "number"} else
               {"count", "count_distinct"} if kind == "boolean" else {"count", "count_distinct", "min", "max"})
        metrics.append(obj({"op": choice(ops), "column": {"const": column},
                            "alias": output_alias}, ("op", "column")))
    dates = [column for column, kind in columns.items() if kind in {"date", "datetime"}]
    grain = ({"time_grain": {**obj({"column": choice(dates), "grain": choice(TIME_GRAINS)}, ("column", "grain")),
                             "description": "Bucket a date column (output column <column>_<grain>, ISO date of the "
                                            "bucket start; weeks start Monday) and group by it first. Needs metrics."}}
             if dates else {})
    return obj({"columns": {**array(choice(columns), 30, 1), "uniqueItems": True},
                "group_by": {**array(choice(columns), 8), "uniqueItems": True}, **grain,
                "filters": array({"oneOf": filters} if filters else {"not": {}}, 16),
                "metrics": array({"oneOf": metrics}, 8),
                "order_by": array(obj({"column": {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]{0,127}$"},
                                       "direction": choice({"asc", "desc"})}, ("column",)), 8),
                "limit": {"type": "integer", "minimum": 1, "maximum": maximum, "default": min(100, maximum)}})


def compile_query(dataset, arguments, config, grant):
    columns = public_columns(dataset)
    maximum = config.get("max_rows", 1000)
    limit = arguments.get("limit", min(100, maximum))
    group = arguments.get("group_by", [])
    metrics = arguments.get("metrics", [])
    explicit = arguments.get("columns", [])
    require(not explicit or not (metrics or group), 422, "invalid_query", "Use columns or grouped metrics.")
    bucket = arguments.get("time_grain")
    require(not (group or bucket) or metrics, 422, "invalid_query", "Grouping requires metrics.")
    selection = group if metrics else explicit or list(columns)[:30]
    select = [quoted(name) for name in selection]
    names = {name.lower() for name in selection}
    output_names = set(selection)
    grouping = [quoted(name) for name in group]
    if bucket:
        column, grain = bucket.get("column"), bucket.get("grain")
        require(columns.get(column) in {"date", "datetime"} and grain in TIME_GRAINS, 422, "invalid_query",
                "time_grain needs a readable date column and one of day, week, month, quarter, year.")
        alias = f"{column}_{grain}"
        require(alias.lower() not in names, 422, "invalid_query", "Use unique output names.")
        expression = f"CAST(DATETRUNC({grain.upper()}, {quoted(column)}) AS DATE)"
        select.insert(0, f"{expression} AS {quoted(alias)}")
        grouping.insert(0, expression)
        names.add(alias.lower())
        output_names.add(alias)
    for metric in metrics:
        column = metric.get("column")
        op = metric["op"]
        require(column in columns or (column is None and op == "count"), 422,
                "invalid_query", "The metric requires a readable column.")
        alias = metric.get("alias", f"{op}_{column}" if column else op)
        require(alias.lower() not in names, 422, "invalid_query", "Use unique metric aliases.")
        names.add(alias.lower())
        output_names.add(alias)
        target = quoted(column) if column else "*"
        if op == "avg" and columns[column] == "integer":
            target = f"CAST({target} AS FLOAT)"
        expression = f"COUNT_BIG(DISTINCT {target})" if op == "count_distinct" else f"{op.upper()}({target})"
        select.append(f"{expression} AS {quoted(alias)}")
    require(select, 422, "invalid_query", "No readable columns are available.")
    where, params = [], []
    for condition in arguments.get("filters", []):
        target, op = quoted(condition["column"]), condition["op"]
        if op in COMPARISONS:
            where.append(f"{target} {COMPARISONS[op]} ?")
            params.append(condition["value"])
        elif op == "in":
            values = condition["value"]
            where.append(f"{target} IN ({', '.join('?' for _ in values)})")
            params.extend(values)
        else:
            where.append(f"{target} IS {'NOT ' if op == 'is_not_null' else ''}NULL")
    scope_col = dataset.get("row_scope_column") or config.get("row_scope_columns", {}).get(dataset["id"])
    if scope_col and grant.row_scopes:
        require(scope_col in grant.row_scopes and any(col["name"] == scope_col for col in dataset["columns"]),
                403, "row_scope", "An applicable row scope is required.")
        where.append(f"{quoted(scope_col)} = ?")
        params.append(grant.row_scopes[scope_col])
    source = quoted(dataset["schema"]) + "." + quoted(dataset["name"])
    sql = f"SELECT TOP ({limit}) {', '.join(select)} FROM {source}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if grouping:
        sql += " GROUP BY " + ", ".join(grouping)
    order = arguments.get("order_by", []) or ([{"column": f"{bucket['column']}_{bucket['grain']}"}] if bucket else [])
    if order:
        require(all(entry["column"] in output_names for entry in order),
                422, "invalid_query", "Sort by a selected column.")
        sql += " ORDER BY " + ", ".join(
            f'{quoted(entry["column"])} {entry.get("direction", "asc").upper()}' for entry in order)
    return Query(sql, tuple(params), [dataset], limit)


def fallback(sql, datasets, config, grant):
    # Reject dialect passthrough, comments, batches, quoted strings outside the AST,
    # and grammar that this policy cannot independently authorize.
    require(len(sql) <= 8000 and not re.search(r"(--|/\*|\*/|;|\x00)", sql),
            422, "sql_policy", "Use one read-only SELECT without comments.")
    try:
        statements = sqlglot.parse(sql, read="tsql")
    except (sqlglot.errors.SqlglotError, RecursionError) as exc:
        raise PolicyError(422, "sql_policy", "SQL could not be parsed.") from exc
    require(len(statements) == 1 and isinstance(statements[0], exp.Select),
            422, "sql_policy", "Use one read-only SELECT.")
    tree = statements[0]
    nodes = list(tree.walk())
    require(len(nodes) <= 250 and all(type(node).__name__ in AST_NAMES for node in nodes),
            422, "sql_policy", "SQL uses syntax outside the supported read-only subset.")
    for node in nodes:
        if isinstance(node, exp.Star):
            # sqlglot keeps EXCEPT/REPLACE/RENAME slots on Star set to None, so test values, not keys.
            require(isinstance(node.parent, exp.Count) and not any(node.args.values()),
                    403, "pii_policy", "Select individual readable columns.")
        if isinstance(node, exp.Literal):
            require(len(node.this) <= 512, 422, "sql_policy", "SQL literal exceeds the allowed size.")
        if isinstance(node, exp.Join):
            require(node.args.get("on") and node.args.get("kind", "").upper() in ("", "INNER", "OUTER")
                    and node.args.get("side", "").upper() in ("", "LEFT", "RIGHT", "FULL")
                    and not node.args.get("method"),
                    422, "sql_policy", "Use explicit joins with an ON condition.")
        if isinstance(node, exp.Table):
            require(set(key for key, value in node.args.items() if value is not None) <= {"this", "db", "alias"}
                    and isinstance(node.this, exp.Identifier) and sql_name(node.name) and sql_name(node.db)
                    and not (node.args.get("alias") and node.args["alias"].args.get("columns")),
                    422, "sql_policy", "Use schema-qualified catalog object names.")
    tables = list(tree.find_all(exp.Table))
    require(1 <= len(tables) <= 4, 422, "sql_policy", "Use between one and four catalog sources.")
    aliases = {}
    for table in tables:
        dataset = datasets.get(f"{table.db}.{table.name}")
        if not dataset:
            # Suggestions come only from sources this identity can already access.
            raise PolicyError(403, "forbidden", "A data source is outside this identity's access.",
                              did_you_mean=difflib.get_close_matches(f"{table.db}.{table.name}".lower(),
                                                                     sorted(datasets), n=3, cutoff=0.6))
        require(not (grant.row_scopes and dataset.get("row_scope_column")),
                403, "row_scope", "Use the typed tool for this row-scoped dataset.")
        alias = table.alias_or_name.lower()
        require(alias not in aliases, 422, "sql_policy", "Use distinct table aliases.")
        aliases[alias] = dataset
    select_aliases = {item.alias.lower() for item in tree.expressions if isinstance(item, exp.Alias)}
    every_column = {entry["name"].lower() for dataset in aliases.values() for entry in dataset["columns"]}
    for col in tree.find_all(exp.Column):
        require(not col.db and not col.catalog and sql_name(col.name),
                422, "sql_policy", "Use supported column references.")
        name = col.name.lower()
        if (not col.table and name in select_aliases and name not in every_column
                and col.find_ancestor(exp.Order) is not None):
            # ORDER BY may name a select-list alias; that expression's columns are checked separately.
            continue
        sources = [aliases[col.table.lower()]] if col.table.lower() in aliases else list(aliases.values()) if not col.table else []
        matched = [entry for dataset in sources for entry in dataset["columns"] if entry["name"].lower() == name]
        if len(matched) != 1 or matched[0]["pii"]:
            # Same code and message whether the column is unknown, ambiguous or restricted; hints list
            # only readable columns of authorized sources, so they reveal nothing about restricted ones.
            readable = sorted({entry["name"] for dataset in sources for entry in dataset["columns"] if not entry["pii"]})
            hint = ("Qualify the column with a table alias."
                    if len([entry for entry in matched if not entry["pii"]]) > 1 and not col.table
                    else "Check the column name and select only readable columns.")
            raise PolicyError(403, "pii_policy", "An unknown, ambiguous, or restricted column was selected.",
                              column=col.sql(dialect="tsql")[:128], hint=hint,
                              did_you_mean=[item for item in difflib.get_close_matches(name, readable, n=3, cutoff=0.6)
                                            if item.lower() != name])
    names = [item.alias_or_name.lower() for item in tree.expressions]
    require(len(names) <= 30 and all(sql_name(name) for name in names) and len(set(names)) == len(names),
            422, "sql_policy", "Give each expression a distinct output name.")
    maximum = config.get("max_rows", 1000)
    limit = tree.args.get("limit")
    if limit:
        size = limit.expression
        require(isinstance(size, exp.Literal) and size.is_int and 1 <= int(size.this) <= maximum
                and not limit.args.get("limit_options") and not limit.args.get("offset"),
                422, "sql_policy", "SQL row limit is outside the permitted range.")
        maximum = int(size.this)
    tree = tree.limit(maximum)
    return Query(tree.sql(dialect="tsql"), (), list(aliases.values()), maximum)
