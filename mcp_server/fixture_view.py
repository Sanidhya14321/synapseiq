"""Checked fixture view construction used by the integrated Curator."""
from copy import deepcopy
import re

from backend.auth import require
from mcp_server.catalog import sql_name
from mcp_server.query import quoted as quote

PII = re.compile(r"(email|telephone|phone|ssn|aadhaar|passport|secret|token)", re.I)

def build_fixture_view(workspace, name, definition, datasets, event=None):
    event = event or {}
    require(isinstance(definition, dict) and set(definition) == {"source", "group_by", "metrics"},
            422, "invalid_definition", "A view definition requires source, grouping and metrics.")
    grouping = definition["group_by"]
    metrics = definition["metrics"]
    require(isinstance(name, str) and re.fullmatch(r"copilot_views\.v_[a-zA-Z0-9_]{1,100}", name)
            and isinstance(grouping, list) and len(grouping) <= 8 and all(isinstance(key, str) for key in grouping)
            and len(set(grouping)) == len(grouping) and isinstance(metrics, dict) and 1 <= len(metrics) <= 12
            and isinstance(definition["source"], str) and definition["source"].startswith("curated.")
            and definition["source"] in datasets,
            422, "invalid_definition", "View definition is outside the sandbox.")
    source = datasets[definition["source"]]
    fields = {field["name"]: field for field in source["columns"] if not field["pii"]}
    columns, projection = [], []
    for key in grouping:
        require(key in fields, 422, "invalid_definition", "Unknown or restricted grouping column.")
        columns.append(deepcopy(fields[key]))
        projection.append(quote(key))
    seen = set(grouping)
    for alias, definition_metric in metrics.items():
        require(isinstance(alias, str) and sql_name(alias) and alias not in seen and not PII.search(alias)
                and isinstance(definition_metric, list) and len(definition_metric) == 2
                and definition_metric[0] in {"sum", "avg", "count", "min", "max"}
                and isinstance(definition_metric[1], str) and definition_metric[1] in fields,
                422, "invalid_definition", "View metric is outside the approved grammar.")
        fn, key = definition_metric
        require(fn not in {"sum", "avg"} or fields[key]["type"] in {"integer", "number"},
                422, "invalid_definition", "Metric requires a numeric column.")
        seen.add(alias)
        columns.append({"name": alias, "type": "integer" if fn == "count" else "number" if fn == "avg" else fields[key]["type"],
                        "pii": False, "description": alias.replace("_", " ")})
        projection.append(f"{fn.upper()}({quote(key)}) AS {quote(alias)}")
    scoped = source.get("row_scope_column")
    # Grouping by the scope boundary keeps fixture views structurally equivalent to approved native views.
    require(not scoped or scoped in grouping, 422, "invalid_definition", "Group by the source access boundary.")
    query = "SELECT " + ", ".join(projection) + f" FROM {quote(source['schema'])}.{quote(source['name'])}"
    if grouping:
        query += " GROUP BY " + ", ".join(map(quote, grouping))
    schema, key = name.split(".")
    return {"name": key, "schema": schema, "qualified_name": name, "description": key[2:].replace("_", " "),
            "id": f"{workspace}/datasets/{source.get('database', workspace)}/{schema}/{key}", "database": source.get("database", workspace),
            "endpoint": source.get("endpoint"), "columns": columns, "view": query, "definition": definition,
            "source_run_id": event.get("source_run_id"), "freshness": event.get("occurred_at"),
            "row_scope_column": scoped, "deny_scoped": source.get("deny_scoped"), "lineage": [definition["source"]]}
