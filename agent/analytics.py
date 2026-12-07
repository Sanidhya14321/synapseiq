"""Resolve fixture analytics against published schemas and approved definitions."""
import re
from dataclasses import dataclass, field

from jsonschema import Draft202012Validator

from agent.analytics_sql import aggregate_sql, projection_sql

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
QUALIFIED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*")
DIMENSIONS = {
    "customer segment": "segment", "product category": "category", "return reason": "reason",
    "sales region": "region", "segment": "segment", "category": "category", "country": "country",
    "region": "region", "reason": "reason",
}


@dataclass(frozen=True)
class Source:
    name: str
    identity: str
    tool: str
    schema: dict
    columns: frozenset[str]
    metadata: dict


def source_catalog(tools):
    sources = {}
    for tool in tools:
        name = tool["name"]
        if not name.startswith("query_"):
            continue
        meta = tool.get("_meta") or tool.get("meta") or {}
        reference = meta.get("source") or tool.get("source")
        if not isinstance(reference, str) or not QUALIFIED.fullmatch(reference):
            continue
        schema = tool["inputSchema"]
        props = schema.get("properties", {})
        columns = props.get("columns", {}).get("items", {}).get("enum") or []
        sources[reference] = Source(reference, meta.get("dataset_id") or reference, name,
                                    schema, frozenset(column for column in columns if isinstance(column, str) and IDENTIFIER.fullmatch(column)), meta)
    return sources


@dataclass(frozen=True)
class Metric:
    source: str
    field: str
    op: str
    alias: str
    date_field: str
    alternatives: tuple[str, ...] = ()
    condition: dict | None = None
    grain: str | None = None


@dataclass
class Analytics:
    tool: str | None = None
    arguments: dict = field(default_factory=dict)
    clarification: str | None = None
    variants: tuple = ()


def clarification(message):
    return Analytics(clarification=message)


def phrase(text, term):
    return re.search(rf"\b{re.escape(term)}\b", text, re.IGNORECASE)


SMALL_NUMBERS = dict(zip(
    ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
     "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
     "eighteen", "nineteen", "twenty"), range(1, 21), strict=True,
))
TENS = dict(zip(("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"),
                range(20, 100, 10), strict=True))
NUMBER = (r"(?:[0-9]{1,6}|(?:" + "|".join(TENS) + r")[- ](?:" + "|".join(list(SMALL_NUMBERS)[:9]) + r")|"
          + "|".join(dict.fromkeys([*SMALL_NUMBERS, *TENS])) + r")")


def requested_limit(value):
    if value.isdecimal():
        return int(value)
    head, _, rest = value.replace("-", " ").partition(" ")
    if rest:
        return TENS[head] + SMALL_NUMBERS[rest]
    return SMALL_NUMBERS.get(value) or TENS[value]


def group_dimensions(text):
    dimension = (r"(?:(?:the|its|their|his|her|our|your|respective|original|originating|associated|"
                 r"corresponding|related|sales|customers?(?:[’']s)?|products?(?:[’']s)?|"
                 r"orders?(?:[’']s)?|purchases?(?:[’']s)?|returns?(?:[’']s)?)\s+){0,6}"
                 r"(segments?|categories|category|countries|country|regions?|reasons?)\b")
    explicit = re.search(r"\b(?:ordered|sorted|ranked|order|sort|rank)\s+by\b", text)
    if explicit:
        text = text[:explicit.start()]
    first = re.search(
        r"\b(?:by|per|for each|for every|from each|in each|within each|across)\s+(?:each\s+)?"
        + dimension, text
    )
    if not first:
        first = re.search(r"\b(?:each|every)\s+" + dimension + r"[’']s\b", text)
    if not first:
        first = re.search(r"\b(?:each|every)\s+" + dimension, text)
        if first and re.match(r"\s+(?:above|below|is|equals|in)\b", text[first.end():]):
            first = None
    if not first:
        first = re.search(r"\b(segments|categories|countries|regions|reasons)[’'](?=\s)", text)
    if not first:
        first = re.search(r"\b(segment|category|country|region|reason)[- ]wise\b", text)
    if not first:
        return []
    rest, requested = text[first.end():], [first[1]]
    while following := re.match(r"\s*(?:,\s*(?:and\s+)?|and\s+)" + dimension, rest):
        requested.append(following[1])
        rest = rest[following.end():]
    plurals = {"segments": "segment", "categories": "category", "countries": "country",
               "regions": "region", "reasons": "reason"}
    return list(dict.fromkeys(plurals.get(item, item) for item in requested))


GRAIN_WORDS = {"daily": "day", "weekly": "week", "monthly": "month", "quarterly": "quarter", "yearly": "year",
               "annual": "year", "annually": "year"}


def time_grain(text):
    """'by month', 'per week', 'monthly', 'each quarter', 'over time'/'trend' (month) -> typed time_grain."""
    if match := re.search(r"\b(?:by|per|each|every|for each|across)\s+(day|week|month|quarter|year)s?\b", text):
        return match[1]
    if match := re.search(r"\b(daily|weekly|monthly|quarterly|yearly|annual|annually)\b", text):
        return GRAIN_WORDS[match[1]]
    if re.search(r"\b(?:over time|trend|trends|trending|time series)\b", text):
        return "month"
    return None


@dataclass(frozen=True)
class Ranking:
    limit: int | None
    direction: str
    dimension: str | None
    measure: str


def ranking_request(text):
    rank = re.search(rf"\b(top|bottom)\s+({NUMBER})\b", text)
    explicit = re.search(r"\b(?:ordered|sorted|ranked|order|sort|rank)\s+by\s+([^;?]+)", text)
    if not rank and not explicit:
        winner = re.search(
            r"\b(?:which|what)\s+(?:customer\s+|product\s+|sales\s+)?"
            r"(segment|category|region|country|reason)\s+(?:had|has|recorded|with|posted|saw)\s+(?:the\s+)?"
            r"(highest|lowest|most|fewest)\s+([^;?]+)", text
        )
        if not winner:
            return None
        return Ranking(1, "desc" if winner[2] in {"highest", "most"} else "asc", winner[1], winner[3])
    limit = requested_limit(rank[2]) if rank else None
    tail = text[rank.end():] if rank else ""
    subject = re.split(r"\b(?:by|with)\b", tail, maxsplit=1)[0].strip()
    label = re.match(r"(?:(?:customer|product|sales|return)\s+)?(segments?|categories|category|countries|country|regions?|reasons?)\b", subject)
    dimension = group_dimensions("by " + label[1])[0] if label else None
    measure = explicit or re.search(r"\b(?:by|with (?:the )?(?:highest|lowest|most|fewest))\s+([^,;?]+)", tail)
    if rank:
        direction = "desc" if rank[1] == "top" else "asc"
    else:
        direction = "desc" if re.search(r"\b(?:desc(?:ending)?|highest first|largest first|newest first|high to low)\b", explicit[1]) else "asc"
    return Ranking(limit, direction, dimension, measure[1] if measure else "")


def ordered_arguments(source, arguments, ranking, field, tie_breakers=()):
    if not ranking:
        return arguments
    properties = source.schema.get("properties", {})
    if not field or "order_by" not in properties:
        return None
    if ranking.limit is not None and ("limit" not in properties or ranking.limit < 1):
        return None
    order = [{"column": field, "direction": ranking.direction},
             *({"column": key, "direction": "asc"} for key in tie_breakers if key != field)]
    bounds = {"limit": ranking.limit} if ranking.limit is not None else {}
    return {**arguments, **bounds, "order_by": order}


def supports_metric(source, metric):
    if metric.op != "count_distinct":
        return True
    alternatives = source.schema.get("properties", {}).get("metrics", {}).get("items", {}).get("oneOf", [])
    for alternative in alternatives:
        properties = alternative.get("properties", {})
        operation, column = properties.get("op", {}), properties.get("column", {})
        advertised_ops = operation.get("enum", [operation.get("const")])
        advertised_columns = column.get("enum", [column.get("const")])
        if metric.op in advertised_ops and metric.field in advertised_columns:
            return True
    return False


def glossary_match(text, glossary, sources):
    matches = []
    for entry in glossary.get("entries", []):
        term = entry.get("term")
        if not isinstance(term, str) or not term or entry.get("status") == "inactive" or not phrase(text, term):
            continue
        matches.append((len(term), entry))
    if not matches:
        return None
    longest = max(length for length, _ in matches)
    definitions = {
        (entry.get("object_name"), str(entry.get("sql_expression", "")), entry["term"])
        for length, entry in matches if length == longest
    }
    if len(definitions) != 1:
        return clarification("Which approved definition and source should I use for that metric?")
    reference, expression, term = definitions.pop()
    source = next((source for source in sources.values()
                   if reference in {source.name, source.identity}), None)
    aggregate = re.fullmatch(
        r"(?i)(SUM|AVG|MIN|MAX|COUNT)\(\s*(?:(DISTINCT)\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\)",
        expression.strip(),
    )
    if (not source or not aggregate or aggregate[3].lower() not in source.columns
            or (aggregate[2] and aggregate[1].lower() != "count")):
        return clarification(f"The approved definition of {term} needs a supported data source or reviewed view.")
    alias = re.sub(r"[^a-z0-9]+", "_", term.lower()).strip("_")
    if not IDENTIFIER.fullmatch(alias):
        return clarification("Which approved output measure should I use?")
    when = "return_date" if "return_date" in source.columns else "order_date"
    op = "count_distinct" if aggregate[2] else aggregate[1].lower()
    return Metric(source.name, aggregate[3].lower(), op, alias, when)


def fixture_metric(text):
    aggregation = "sum" if re.search(r"\b(?:total|sum)\s+(?:net|gross|refund|order)\b", text) else next((op for op, terms in (
        ("avg", ("average", "avg", "mean")), ("max", ("max", "maximum", "highest", "greatest", "largest", "biggest", "most expensive")),
        ("min", ("min", "minimum", "lowest", "least", "smallest", "cheapest")),
    ) if any(phrase(text, term) for term in terms)), "sum")
    count = bool(re.search(r"\b(?:count|how many|number of|total (?:orders|returns|customers)|(?:most|fewest) (?:orders|returns|customers))\b", text))
    distinct = bool(re.search(r"\b(?:distinct|unique|different|unduplicated)\b", text))
    return_period = bool(re.search(
        r"\b(?:return date|refund date|reason|processed returns?|returns? (?:recorded|received|reported|processed|logged)|damaged|damage|wrong item|changed mind)\b",
        text,
    ))
    orders, order_facts, returns, return_facts = (
        "curated.orders", "curated.order_facts", "curated.returns", "curated.return_facts"
    )
    cohort = bool(re.search(r"\borders? (?:placed|made|created|booked)\b|\border date\b", text))
    event_axis = "order_date" if cohort else "return_date"
    if phrase(text, "return rate") or phrase(text, "percentage of orders returned"):
        return Metric(order_facts, "returned_flag", "avg", "return_rate", "order_date")
    if re.search(r"\breturned orders?\b|\borders? (?:(?:that )?were )?returned\b|\borders?(?: ids?)? (?:with|having|that had) (?:a(?:n eligible)? )?returns?\b", text):
        if return_period:
            return Metric(return_facts, "order_id", "count_distinct", "returned_order_count", event_axis,
                          (returns,), grain="return_event")
        return Metric(order_facts, "order_id", "count", "returned_order_count", "order_date",
                      condition={"column": "returned_flag", "op": "eq", "value": 1})
    if re.search(r"\b(?:net revenue|net sales|net earnings|net income|after refunds)\b", text):
        return Metric(order_facts, "net_amount", aggregation, "net_revenue", "order_date")
    if re.search(r"\b(?:refunds?|refunded|return events?|refund amount|refund value)\b", text):
        if count:
            return Metric(returns, "return_id", "count_distinct" if distinct else "count", "return_count",
                          event_axis, (return_facts,), grain="return_event")
        alias = "total_refund_amount" if aggregation == "sum" else f"{aggregation}_refund_amount"
        return Metric(returns, "refund_amount", aggregation, alias, event_axis, (return_facts,), grain="return_event")
    if count and re.search(r"\b(?:returns?|return events?)\b", text):
        # A later customer phrase can constrain the events without changing their grain.
        returns_first = re.search(r"\b(?:counts?|how many|number of|total)\s+(?:the\s+)?(?:individual\s+|distinct\s+|unique\s+)?returns?\b", text)
        if returns_first:
            return Metric(returns, "return_id", "count_distinct" if distinct else "count", "return_count",
                          event_axis, (return_facts,), grain="return_event")
    if count and re.search(r"\b(?:buyers|shoppers|customers? (?:who|that) (?:bought|ordered|placed|made)|customers? (?:with|placing) orders?)\b", text):
        return Metric(orders, "customer_id", "count_distinct", "customer_count", "order_date")
    if count and re.search(r"\bcustomers?\b", text) and not re.search(r"\borders?\b", text):
        return Metric("curated.customers", "customer_id", "count_distinct" if distinct else "count",
                      "customer_count", "signup_date")
    if count and re.search(r"\b(?:orders?|purchases?)\b", text):
        return Metric(orders, "order_id", "count_distinct" if distinct else "count", "order_count", "order_date", (order_facts,))
    if (re.search(r"\b(?:order amounts?|order value|sales|spend|gross revenue|gross bookings|order sales|sales amount)\b", text)
            or aggregation in {"min", "max"} and re.search(r"\b(?:order|purchase)\b.*\b(?:amount|price|value)\b", text)):
        alias = "total_amount" if aggregation == "sum" else f"{aggregation}_order_amount"
        return Metric(orders, "order_amount", aggregation, alias, "order_date", (order_facts,))
    if count and re.search(r"\breturns?\b", text):
        return Metric(returns, "return_id", "count_distinct" if distinct else "count", "return_count",
                      event_axis, (return_facts,), grain="return_event")
    return None


def reviewed_view(sources, names, metric, dimensions, filters, periods, ranking):
    candidates = []
    for candidate in sources.values():
        review = candidate.metadata.get("reviewed_view")
        if candidate.tool not in names or not candidate.name.startswith("copilot_views.") or not isinstance(review, dict):
            continue
        group = review.get("group_by")
        measures = review.get("metrics")
        base = sources.get(metric.source)
        if (not base or review.get("source") not in {base.name, base.identity}
                or not isinstance(group, list) or set(group) != set(dimensions)
                or not isinstance(measures, (list, dict)) or metric.alias not in measures
                or not {metric.alias, *dimensions}.issubset(candidate.columns)
                or any(item["column"] not in dimensions for item in filters)):
            continue
        if metric.op != "sum" or metric.condition or periods:
            continue
        args = {"columns": [*dimensions, metric.alias]}
        if filters:
            args["filters"] = filters
        args = ordered_arguments(candidate, args, ranking, metric.alias, dimensions)
        if args and Draft202012Validator(candidate.schema).is_valid(args):
            candidates.append(Analytics(candidate.tool, args))
    if len(candidates) == 1:
        return candidates[0]
    return None


PROJECTION_ALIASES = {"order IDs": "order_id", "order numbers": "order_id", "IDs of orders": "order_id",
                      "return IDs": "return_id", "return numbers": "return_id", "customer IDs": "customer_id",
                      "customer numbers": "customer_id", "IDs of customers": "customer_id",
                      "order dates": "order_date", "return dates": "return_date", "product categories": "category",
                      "customer segments": "segment", "segments": "segment", "countries": "country",
                      "categories": "category", "regions": "region", "reasons": "reason",
                      "refund amounts": "refund_amount",
                      "order amounts": "order_amount", "return reasons": "reason"}
RETURN_REASONS = {"damaged": "Damage", "damage": "Damage", "poor fit": "Fit", "size issue": "Fit",
                  "wrong item": "Wrong item", "changed mind": "Changed mind"}


def projection_request(text, sources, names, filters, periods, make_period_filters, where_sql, ranking):
    if not ranking and not re.search(r"\b(?:list|show|display|which|give|return|include|provide|retrieve)\b", text):
        return None
    if group_dimensions(text) or (ranking and ranking.dimension) or re.search(
        r"\b(?:count|how many|number of|average|avg|mean|sum|total|rate|percentage|maximum|minimum|revenue)\b", text
    ):
        return None
    fields = {column for asset in sources.values() for column in asset.columns}
    explicit_fields = re.findall(r"`([a-z_][a-z0-9_]*)`", text)
    if any(field not in fields for field in explicit_fields):
        return clarification("One or more requested fields are unavailable in this workspace.")
    aliases = {field.replace("_", " "): field for field in fields}
    aliases.update({key.lower(): value for key, value in PROJECTION_ALIASES.items() if value in fields})
    aliases.update({key: value for key, value in DIMENSIONS.items() if value in fields})

    def referenced_fields(value):
        found = [(match.start(), -len(label), column) for label, column in aliases.items()
                 if (match := phrase(value.replace("_", " "), label))]
        return list(dict.fromkeys(column for _, _, column in sorted(found)))

    # Only inspect the projection clause. Filter subjects may name additional fields.
    boundaries = (r"\b(?:where|in|for|during|that|whose|because|from|ordered by|sorted by|ranked by|"
                  r"with\s+(?:an?\s+)?(?:refund amount|order amount|order value|net amount)"
                  r"\s+(?:is\s+)?(?:at least|at most|over|under|above|below|greater than|less than|equals|between)")
    target = re.split(boundaries + (r"|by)\b" if ranking else r")\b"), text, maxsplit=1)[0]
    projection = referenced_fields(target)
    named_fields = bool(projection)
    if not projection:
        entity = re.search(
            r"\b(?:which|list|show|display|top\s+\d+|bottom\s+\d+)\s+"
            r"(?:(?:the|all|matching|returned)\s+)*(orders|returns|customers|regions)\b", text
        )
        if not entity:
            return None
        projection = [{"orders": "order_id", "returns": "return_id",
                       "customers": "customer_id", "regions": "region_name"}[entity[1]]]
    rank_fields = referenced_fields(ranking.measure) if ranking else []
    if ranking and len(rank_fields) != 1:
        return clarification("Which available field should I use to rank those rows?")
    sort_field = rank_fields[0] if rank_fields else None
    if sort_field and not named_fields and sort_field not in projection:
        # "Top 10 orders by amount" names an entity, not fields: show the value the rows are ranked by.
        # Named fields ("Top 2 order IDs by amount") are returned exactly as requested.
        projection = [*projection, sort_field]
    if len(periods) > 1:
        return clarification("Choose one period for this row listing.")
    here = re.findall(QUALIFIED, text)
    related_returns = bool(re.search(r"\b(?:returns?|returned|refunds?|damaged)\b", text))
    order_grain = bool(re.search(
        r"\b(?:per (?:returned )?order|each (?:returned )?order|(?:which|list|show|display) (?:the )?returned orders|which orders)\b",
        text,
    ))
    has_event_detail = any(field in projection for field in ("return_id", "return_date", "reason"))
    has_event_filter = any(item["column"] in {"return_date", "reason"} for item in filters)
    returns = related_returns and not (order_grain and not (has_event_detail or has_event_filter))
    if returns:
        # Row listings preserve return-event multiplicity unless the user requests distinct rows.
        grain = ("curated.return_facts", "curated.returns")
        date_field = "order_date" if re.search(r"\borders? (?:placed|made|created)\b", text) else "return_date"
    elif order_grain and related_returns:
        grain, date_field = ("curated.order_facts",), "order_date"
        if re.search(r"\b(?:returned|orders?(?: ids?)? with (?:a )?returns?)\b", text):
            filters = [*filters, {"column": "returned_flag", "op": "eq", "value": 1}]
    elif any(item.startswith("customer_") for item in projection) and not ({"order_id", "order_date"} & set(projection)):
        grain, date_field = ("curated.customers",), "signup_date"
    elif "region_name" in projection:
        grain, date_field = ("curated.regions",), None
    else:
        grain, date_field = ("curated.orders", "curated.order_facts"), "order_date"
    if periods and not date_field:
        return clarification("Which dated dataset should I use for this period?")
    if periods:
        filters = [*filters, *make_period_filters(date_field, periods[0])]
    limit_match = re.search(rf"\b(?:first|only|up to|limit(?:ed)?(?: to)?)\s+({NUMBER})\b", text)
    limit = requested_limit(limit_match[1]) if limit_match else None
    distinct = bool(re.search(r"\b(?:distinct|unique|deduplicated)\b", target)
                    or (returns and projection == ["customer_id"] and phrase(target, "which customers")))
    expected_grain = "return_event" if returns else "order" if date_field == "order_date" else None
    candidates = [source for name in (here or grain) if (source := sources.get(name))
                  and (not returns or source.name in grain)
                  and (not expected_grain or source.metadata.get("row_grain") in {None, expected_grain})]
    required = {*projection, *(item["column"] for item in filters)}
    for source in candidates:
        if distinct or source.tool not in names or not required.issubset(source.columns):
            continue
        arguments = {"columns": projection}
        if filters:
            arguments["filters"] = filters
        if limit is not None:
            arguments["limit"] = limit
        tie_breakers = [field for field in projection if field.endswith("_id")]
        arguments = ordered_arguments(source, arguments, ranking,
                                      sort_field if sort_field in projection else None, tie_breakers)
        if arguments and Draft202012Validator(source.schema).is_valid(arguments):
            return Analytics(source.tool, arguments)
    if "run_readonly_sql" in names and (not distinct or not sort_field or sort_field in projection):
        for source in candidates:
            sql = projection_sql(source, projection, filters, sources, where_sql, rank=ranking,
                                 sort_field=sort_field, distinct=distinct, limit=limit)
            if sql:
                return Analytics("run_readonly_sql", {"sql": sql})
    return clarification("Which available dataset contains those fields and ordering at the requested row grain?")


def numeric_filters(text):
    operands = {
        "order amount": "order_amount", "order value": "order_amount",
        "refund amount": "refund_amount", "net amount": "net_amount",
    }
    comparisons = {
        "at least": "gte", "at most": "lte", "greater than": "gt", "less than": "lt",
        "over": "gt", "under": "lt", "above": "gt", "below": "lt", "equals": "eq",
    }
    predicate = (r"\b(" + "|".join(operands) + r")\s+(?:is\s+)?(" + "|".join(comparisons)
                 + r")\s*(?:[$₹]\s*)?([0-9]+(?:\.[0-9]+)?)\b")
    return [{"column": operands[field], "op": comparisons[operation], "value": float(value)}
            for field, operation, value in re.findall(predicate, text)]


def plan_analytics(text, tools, glossary, filters, periods, make_period_filters, where_sql):
    sources = source_catalog(glossary.get("_discovered_tools", tools))
    if not sources:
        return None
    names = {tool["name"] for tool in tools}
    if re.search(r"\b(?:excluding|except|outside|without)\s+\w+", text):
        return clarification("Please specify the inclusion or exclusion filter for that analysis.")
    if re.search(r"\b(?:region|category)\s+(?:is|equals)\b", text) and not filters:
        return clarification("Which known region or category value should I use as the filter?")
    ranking = ranking_request(text)
    comparisons = numeric_filters(text)
    if re.search(r"\b(?:order amount|order value|refund amount|net amount)\s+(?:is\s+)?between\b", text):
        return clarification("Please express that range as an explicit lower and upper bound.")
    filters = [*filters, *comparisons]
    reasons = list(dict.fromkeys(value for label, value in RETURN_REASONS.items() if phrase(text, label)))
    if reasons:
        filters = [*filters, {"column": "reason", "op": "in" if len(reasons) > 1 else "eq",
                              "value": reasons if len(reasons) > 1 else reasons[0]}]
    grain = time_grain(text)
    if not grain and (projected := projection_request(text, sources, names, filters, periods, make_period_filters,
                                                      where_sql, ranking)):
        return projected
    # An approved definition takes precedence over fixture vocabulary.
    if ranking and ranking.dimension and ranking.measure and not re.search(
        r"\b(?:and|plus)\s+(?:total|sum|count|number of|average|avg|maximum|minimum)\b", text
    ):
        explicit_measure = glossary_match(ranking.measure, glossary, sources) or fixture_metric(ranking.measure)
        if explicit_measure and not isinstance(explicit_measure, Analytics):
            requested = [explicit_measure]
        else:
            requested = [glossary_match(text, glossary, sources) or fixture_metric(text)]
    else:
        pieces = re.split(r"\b(?:and|plus)\s+(?=(?:total|sum|count|number of|average|avg|maximum|minimum)\b)", text)
        requested = [glossary_match(piece, glossary, sources) or fixture_metric(piece) for piece in pieces]
    if problem := next((item for item in requested if isinstance(item, Analytics)), None):
        return problem
    if grain and not any(requested) and (noun := re.search(r"\b(orders|returns|refunds|customers)\b", text)):
        # "Orders by month" names no measure: count the entity per bucket.
        counted = fixture_metric(f"number of {noun[1]}")
        if counted and not isinstance(counted, Analytics):
            requested = [counted]
    dimensions = group_dimensions(text)
    if not dimensions and not ranking and re.search(r"\b(?:grouped|split|broken down) by\b", text):
        return clarification("Which available dimension should I group by?")
    if ranking and ranking.dimension:
        dimensions = list(dict.fromkeys([ranking.dimension, *dimensions]))
    if not any(requested):
        if ranking:
            return clarification("Which measure should I use for that ranking?")
        if dimensions or re.search(r"\b(?:revenue|performance|conversion|rate)\b", text):
            return clarification("Which measure should I use, and what is its definition or denominator?")
        return None
    if any(item is None for item in requested):
        return clarification("Specify the field or approved definition for each requested measure.")
    metric, *siblings = requested
    if len({item.alias for item in requested}) != len(requested):
        return clarification("Which measure should I use for each requested output?")
    rank_metric = None
    if ranking:
        if not dimensions:
            return clarification("Which groups should I rank by that measure?")
        rank_match = glossary_match(ranking.measure, glossary, sources) or fixture_metric(ranking.measure)
        if isinstance(rank_match, Analytics):
            return rank_match
        rank_metric = next((item for item in requested if rank_match and item.alias == rank_match.alias), None)
        if rank_metric is None and len(requested) == 1 and not ranking.measure:
            rank_metric = metric
        if rank_metric is None:
            return clarification("Which of the requested measures should determine the ranking?")
    shared_sources = set.intersection(*({item.source, *item.alternatives} for item in requested))
    if not shared_sources or any(
        item.date_field != metric.date_field or item.condition != metric.condition for item in siblings
    ):
        return clarification("These measures use different dates or row grains. Ask for them separately.")
    if phrase(text, "gross") and phrase(text, "net"):
        return clarification("Do you want gross revenue, net revenue, or a comparison of both?")
    qualified = re.findall(QUALIFIED, text)
    if qualified and any(ref not in {metric.source, *metric.alternatives} for ref in qualified):
        return clarification("The specified dataset does not match this measure's grain. Which source should I use?")
    if not siblings and not qualified and not grain and (review := reviewed_view(sources, names, metric, dimensions, filters, periods, ranking)):
        return review
    if metric.condition:
        filters = [*filters, metric.condition]
    required = {*(item.field for item in requested), *dimensions, *(predicate["column"] for predicate in filters)}
    if periods or grain:
        required.add(metric.date_field)
    explicitly_joined = bool(re.search(r"\bjoin(?:ed|ing)?\b", text))
    candidates = [sources.get(name) for name in (metric.source, *metric.alternatives)
                  if name in shared_sources and (not qualified or name in qualified)]
    if not explicitly_joined:
        for source in candidates:
            expected_grain = metric.grain or {"order_date": "order", "return_date": "return_event"}.get(metric.date_field)
            if (not source or source.tool not in names or not required.issubset(source.columns)
                    or not all(supports_metric(source, item) for item in requested)
                    or (expected_grain and source.metadata.get("row_grain") not in {None, expected_grain})):
                continue
            args = {"metrics": [{"op": item.op, "column": item.field, "alias": item.alias} for item in requested]}
            if dimensions:
                args["group_by"] = dimensions
            if grain:
                args["time_grain"] = {"column": metric.date_field, "grain": grain}
            if filters:
                args["filters"] = filters
            args = ordered_arguments(source, args, ranking, rank_metric.alias if rank_metric else None, dimensions)
            if args is None:
                continue
            variants = tuple((period[0], {**args, "filters": [*filters, *make_period_filters(metric.date_field, period)]})
                             for period in periods)
            if len(variants) > 3:
                return clarification("Choose up to three periods.")
            if all(Draft202012Validator(source.schema).is_valid(item) for item in ([v[1] for v in variants] or [args])):
                if len(variants) <= 1:
                    return Analytics(source.tool, variants[0][1] if variants else args)
                return Analytics(source.tool, args, variants=variants)

    if grain:
        return clarification(f"Which dataset should I use to show that measure by {grain}?")
    if "run_readonly_sql" not in names:
        return clarification("This analysis needs a reviewed dataset at the requested grain.")
    if len(periods) > 1:
        return clarification("Choose one period for the joined analysis.")
    if periods:
        filters = [*filters, *make_period_filters(metric.date_field, periods[0])]
    for source in candidates:
        if source and (sql := aggregate_sql(
            source, requested, dimensions, filters, sources, where_sql, explicitly_joined, ranking, rank_metric
        )):
            return Analytics("run_readonly_sql", {"sql": sql})
    return clarification("I could not connect the requested measure and dimensions through the available governed sources.")
