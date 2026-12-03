"""Render SQL fallback queries against the fixture relationship catalog."""

# Synthetic relationship metadata until the backend exposes a dedicated relationship catalog.
FIXTURE_KEYS = {
    "curated.orders": ("curated.customers", (("customer_id", "customer_id"), ("region", "region"))),
    "curated.returns": ("curated.orders", (("order_id", "order_id"), ("region", "region"))),
}
REGION_KEY = ("curated.regions", (("region", "region_name"),))
DIMENSION_SOURCE = {"segment": "curated.customers", "country": "curated.regions", "reason": "curated.returns"}


def sql_binding(source, catalog, explicitly_joined=False):
    aliases = {source.name: "s0"}
    joins = []

    def reach(target):
        for origin in tuple(aliases):
            current = origin
            visited = set()
            while current not in visited and current != target:
                visited.add(current)
                edge = REGION_KEY if target == REGION_KEY[0] and "region" in catalog[current].columns else FIXTURE_KEYS.get(current)
                if not edge:
                    break
                dest, keys = edge
                if dest not in catalog or not all(
                    left in catalog[current].columns and right in catalog[dest].columns for left, right in keys
                ):
                    break
                if dest not in aliases:
                    aliases[dest] = f"s{len(aliases)}"
                    condition = " AND ".join(f"{aliases[current]}.{left} = {aliases[dest]}.{right}" for left, right in keys)
                    joins.append(f"JOIN {dest} AS {aliases[dest]} ON {condition}")
                current = dest
            if current == target:
                return aliases[target]
        return None

    def column(field):
        if field in source.columns and not (explicitly_joined and field in DIMENSION_SOURCE):
            return f"s0.{field}"
        target = DIMENSION_SOURCE.get(field, "curated.orders" if field in {"category", "region", "order_date", "customer_id"} else None)
        if target and target in catalog and field in catalog[target].columns:
            alias = reach(target)
            if alias:
                return f"{alias}.{field}"
        return None

    return column, joins


def sql_selection(expressions, source, joins, where_sql, filters, predicates, *, distinct=False, limit=None):
    if limit is not None and not 1 <= limit <= 1000:
        return None
    bound = f" TOP ({limit})" if limit is not None else ""
    statement = f"SELECT{' DISTINCT' if distinct else ''}{bound} {', '.join(expressions)} FROM {source.name} AS s0"
    statement += (" " + " ".join(joins)) if joins else ""
    return statement + where_sql(filters, predicates)


def projection_sql(source, projection, filters, catalog, where_sql, *, rank, sort_field, distinct, limit):
    column, joins = sql_binding(source, catalog)
    fields = [column(item) for item in projection]
    predicates = {item["column"]: column(item["column"]) for item in filters}
    order = column(sort_field) if rank else None
    if None in fields or None in predicates.values() or (rank and not order):
        return None
    ties = [column(item) for item in projection if item.endswith("_id") and item != sort_field]
    statement = sql_selection(fields, source, joins, where_sql, filters, predicates,
                              distinct=distinct, limit=rank.limit if rank and rank.limit is not None else limit)
    if statement and rank:
        statement += " ORDER BY " + ", ".join([f"{order} {rank.direction.upper()}", *(f"{tie} ASC" for tie in ties)])
    return statement


def aggregate_sql(source, metrics, dimensions, filters, catalog, where_sql, explicitly_joined=False,
                  ranking=None, rank_metric=None):
    column, joins = sql_binding(source, catalog, explicitly_joined)
    groups = [column(item) for item in dimensions]
    predicates = {item["column"]: column(item["column"]) for item in filters}
    if any(metric.field not in source.columns for metric in metrics) or None in groups or None in predicates.values():
        return None
    outputs = []
    for metric in metrics:
        value = f"s0.{metric.field}"
        if metric.op == "count_distinct":
            expression = f"COUNT(DISTINCT {value})"
        elif metric.alias == "return_rate" and metric.op == "avg":
            expression = f"SUM({value}) * 1.0 / COUNT({value})"
        else:
            expression = f"{metric.op.upper()}({value})"
        outputs.append(f"{expression} AS {metric.alias}")
    statement = sql_selection([*groups, *outputs], source, joins, where_sql, filters, predicates,
                              limit=ranking.limit if ranking else None)
    if not statement:
        return None
    if groups:
        statement += " GROUP BY " + ", ".join(groups)
    if ranking:
        expression = next(output.rsplit(" AS ", 1)[0] for output in outputs if output.endswith(f" AS {rank_metric.alias}"))
        statement += " ORDER BY " + ", ".join([f"{expression} {ranking.direction.upper()}",
                                               *(f"{group} ASC" for group in groups)])
    return statement
