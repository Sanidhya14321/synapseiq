import math
from collections.abc import Mapping
from html import escape

from agent.contracts import Record

PENDING = {"queued", "running", "submitted", "accepted", "submitting", "submission_unknown"}
FAILURES = {"error", "failed", "denied", "blocked", "declined", "expired"}


def result_rows(result: Record):
    return result.get("rows", result.get("predictions"))


def verify(result: Record) -> str:
    rows = result_rows(result)
    if rows is None:
        return ""
    if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
        return "invalid_rows"
    if not rows:
        return "empty"
    for row in rows:
        for field, value in row.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if not math.isfinite(value):
                    return "invalid_number"
                key = field.lower()
                if (any(term in key for term in ("probability", "return_rate", "risk_score"))
                        and "percent" not in key and not 0 <= value <= 1):
                    return "invalid_fraction"
                if key.endswith("_percent") and not 0 <= value <= 100:
                    return "invalid_percent"
    return ""


def safe(value) -> str:
    rendered = escape(str(value), quote=False)
    return "".join("\\" + char if char in "\\`*_{}[]()|!~" else char for char in rendered).replace("\n", " ")


def chart(rows: list[Record]) -> Record | None:
    if not 2 <= len(rows) <= 30:
        return None
    columns = list(rows[0])
    dimensions = [col for col in columns if all(isinstance(row.get(col), str) for row in rows)]
    measure = next((col for col in columns if all(type(row.get(col)) in {int, float} for row in rows)), None)
    if not dimensions or not measure:
        return None
    for size in range(1, min(3, len(dimensions)) + 1):
        labels = [" · ".join(row[key] for key in dimensions[:size]) for row in rows]
        if len(set(labels)) == len(rows):
            return {"x_label": " / ".join(dimensions[:size]), "y_label": measure,
                    "x": labels, "y": [row[measure] for row in rows]}
    return None


def describe_results(results: list[Record]) -> tuple[str, list[Record]]:
    blocks, visuals = [], []
    for result in results:
        status = result.get("status", "ok")
        if status in FAILURES and not result.get("job_id"):
            code = result.get("code", "")
            message = "This action was declined." if status == "declined" else (
                "Access was restricted for this request." if status in {"denied", "blocked"} or
                code in {"restricted_data", "forbidden", "pii", "permission_denied"} else
                "The service could not complete this action."
            )
            blocks.append(message)
            continue

        rows = result_rows(result)
        issue = verify(result)
        if issue:
            blocks.append("The query returned no matching rows." if issue == "empty" else
                          "The returned values failed verification. Check the requested measure and units.")
            continue
        source = result.get("dataset_id") or result.get("model_id")
        header = f"**{safe(source)}**" if source else ""
        pieces = [header] if header else []
        if rows:
            columns = list(dict.fromkeys(key for row in rows[:20] for key in row))[:24]
            pieces.append(f"Returned **{len(rows)}** row{'s' if len(rows) != 1 else ''}.")
            if len(rows) == 1:
                pieces.append(" · ".join(f"{safe(key)}: **{safe(rows[0].get(key, ''))}**" for key in columns))
            if columns:
                pieces.append("| " + " | ".join(map(safe, columns)) + " |\n"
                              "| " + " | ".join("---" for _ in columns) + " |\n" +
                              "\n".join("| " + " | ".join(safe(row.get(col, "")) for col in columns) + " |"
                                        for row in rows[:20]))
            if len(rows) > 20:
                pieces.append("Showing the first 20 rows.")
            if (spec := chart(rows)) is not None:
                visuals.append(spec)
        if result.get("columns") and rows is None:
            columns = result["columns"]
            pieces.append("**Columns**\n" + "\n".join(
                f"- {safe(col.get('name', ''))}: {safe(col.get('type', col.get('data_type', '')))} "
                f"{safe(col.get('description') or '')}".strip() if isinstance(col, dict) else f"- {safe(col)}"
                for col in columns
            ))
        for label, key in (
            ("Status", "status"), ("Job", "job_id"), ("Output", "output_ref"),
            ("Workspace", "workspace_id"), ("Source run", "source_run_id"), ("Data refreshed", "freshness"),
            ("Catalog checked", "catalog_checked_at"), ("Model version", "model_version"),
            ("Correlation", "correlation_id"), ("Drift score", "drift_score"),
            ("Publication", "publication_id"), ("Schedule", "schedule_id"), ("Pipeline", "pipeline_id"),
            ("Pipeline name", "pipeline"),
        ):
            if result.get(key) is not None:
                pieces.append(f"{label}: {safe(result[key])}")
        if result.get("dataset_ids") and not result.get("sources"):
            pieces.append("Dataset scope: " + ", ".join(map(safe, result["dataset_ids"])))
        if sources := result.get("sources"):
            lines = []
            for item in sources:
                if isinstance(item, dict):
                    summary = [safe(item.get("object_name") or item.get("dataset_id") or "Source")]
                    for field, label in (("source_run_id", "run"), ("freshness", "refreshed"),
                                         ("catalog_checked_at", "catalog checked")):
                        if item.get(field):
                            summary.append(f"{label} {safe(item[field])}")
                    lines.append("- " + " · ".join(summary))
                else:
                    lines.append("- " + safe(item))
            pieces.append("**Sources**\n" + "\n".join(lines))
        if period_sources := result.get("period_sources"):
            period_details = []
            for item in period_sources:
                names = []
                for source in item.get("sources", []):
                    if isinstance(source, dict):
                        label = source.get("object_name") or source.get("dataset_id")
                        if label:
                            names.append(safe(label) + (f" · run {safe(source['source_run_id'])}"
                                                        if source.get("source_run_id") else ""))
                if names:
                    period_details.append(f"- {safe(item['period'])}: {', '.join(names)}")
            if period_details:
                pieces.append("**Period sources**\n" + "\n".join(period_details))
        if lineage := result.get("lineage"):
            items = lineage if isinstance(lineage, list) else [lineage]
            chains = [item.get("lineage", {}) if isinstance(item, dict) and "lineage" in item else item for item in items]
            lines = [safe(item) for item in chains if item]
            if lines:
                pieces.append("**Lineage**\n" + "\n".join("- " + item for item in lines))
        if result.get("drift_detected") is not None:
            pieces.append("Drift detected." if result["drift_detected"] else "No drift exceeded the configured threshold.")
        if isinstance(result.get("psi"), dict):
            label = f"**Population Stability Index · threshold {safe(result['threshold'])}**" if result.get("threshold") is not None else "**Population Stability Index**"
            pieces.append(label + "\n" + "\n".join(f"- {safe(feature)}: {safe(value)}"
                                                       for feature, value in result["psi"].items()))
        if result.get("drift_features"):
            pieces.append("Drift features: " + ", ".join(map(safe, result["drift_features"])))
        if result.get("periods_without_rows"):
            pieces.append("No rows for: " + ", ".join(map(safe, result["periods_without_rows"])))
        if result.get("job_id") and status in PENDING:
            pieces.append(f"Ask **job status {safe(result['job_id'])}** for the latest update.")
        blocks.append("\n\n".join(pieces) if pieces else "The tool completed.")
    return "\n\n".join(blocks), visuals


def result_contract(tool: str, arguments: Record, metadata: Record) -> Record:
    from sqlglot import exp, parse_one
    from sqlglot.errors import ParseError

    if tool == "run_readonly_sql":
        try:
            tree = parse_one(arguments["sql"], read="tsql")
        except (KeyError, ParseError, RecursionError):
            return {"tabular": True}
        if not isinstance(tree, exp.Select):
            return {"tabular": True}
        fields = [projection.alias_or_name for projection in tree.expressions]
        grouping = tree.args.get("group")
        aliases = {projection.unalias().sql(): projection.alias_or_name for projection in tree.expressions}
        groups = [aliases[item.sql()] for item in grouping.expressions if item.sql() in aliases] if grouping else []
        return {
            "tabular": True, "fields": fields if all(fields) else [],
            "groups": groups if grouping and len(groups) == len(grouping.expressions) else [],
            "one_row": bool(not grouping and all(
                projection.find(exp.AggFunc) is not None for projection in tree.expressions
            )),
            "sources": [f"{table.db}.{table.name}" for table in tree.find_all(exp.Table) if table.db],
            "limit": (int(limit.this) if (clause := tree.args.get("limit"))
                      and isinstance(limit := clause.expression, exp.Literal) and limit.is_int else None),
        }
    if not tool.startswith("query_"):
        return {}
    groups = arguments.get("group_by", [])
    if isinstance(bucket := arguments.get("time_grain"), dict) and bucket.get("column") and bucket.get("grain"):
        groups = [f"{bucket['column']}_{bucket['grain']}", *groups]  # the backend's bucket column comes first
    metrics = arguments.get("metrics", [])
    projection = arguments.get("columns", [])
    if projection and isinstance(review := metadata.get("reviewed_view"), dict):
        reviewed_groups = review.get("group_by", [])
        if set(reviewed_groups) <= set(projection):
            groups = reviewed_groups
    fields = [*groups, *(metric.get("alias") or (f"{metric['op']}_{metric['column']}" if metric.get('column') else metric['op']) for metric in metrics)]
    return {
        "tabular": True, "fields": projection or fields, "groups": groups,
        "one_row": bool(metrics and not groups), "limit": arguments.get("limit"),
        "order_by": arguments.get("order_by", []),
        "sources": [metadata["source"]] if metadata.get("source") else [],
        "dataset_id": metadata.get("dataset_id"),
    }


def verify_contract(result: Record, contract: Record, workspace: str, actor: str, correlation: str) -> str:
    from json import dumps

    for key, expected in (("workspace_id", workspace), ("actor", actor), ("correlation_id", correlation)):
        if result.get(key) is not None and result[key] != expected:
            return "response_identity_mismatch"
    rows = result_rows(result)
    if rows is None:
        return "missing_rows" if contract.get("tabular") else ""
    numeric = verify(result)
    if numeric and numeric != "empty":
        return numeric
    if result.get("row_count") is not None and (type(result["row_count"]) is not int or result["row_count"] != len(rows)):
        return "row_count_mismatch"
    if sources := contract.get("sources"):
        actual = {value["object_name"].casefold(): value for value in result.get("sources", [])
                  if isinstance(value, dict) and isinstance(value.get("object_name"), str)}
        if not {source.casefold() for source in sources} <= actual.keys():
            return "source_mismatch"
        if (expected_id := contract.get("dataset_id")) and actual[sources[0].casefold()].get("dataset_id") != expected_id:
            return "source_mismatch"
    fields = contract.get("fields", [])
    if fields and any({str(key).casefold() for key in row} != {field.casefold() for field in fields} for row in rows):
        return "projection_mismatch"
    if (contract.get("one_row") and len(rows) > 1
            or contract.get("limit") is not None and len(rows) > contract["limit"]):
        return "result_grain_mismatch"
    if groups := contract.get("groups"):
        groups = [field.casefold() for field in groups]
        values = [{str(key).casefold(): value for key, value in row.items()} for row in rows]
        keys = [dumps([row[field] for field in groups], sort_keys=True, default=str) for row in values]
        if len(set(keys)) != len(keys):
            return "duplicate_group"
    order = contract.get("order_by") or []
    if order:
        field, direction = order[0]["column"], order[0].get("direction", "asc")
        values = [row.get(field) for row in rows if row.get(field) is not None]
        # Numeric order is independent of database collation. The backend owns text and NULL ordering.
        if (values and all(type(value) in {int, float} for value in values)
                and values != sorted(values, reverse=direction == "desc")):
            return "result_order_mismatch"
    return numeric
