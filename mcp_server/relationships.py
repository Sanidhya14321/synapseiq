"""Policy for the reviewed retail views deployed by the Azure owner."""
from copy import deepcopy


ORDERS = "curated.orders"
RETURNS = "curated.returns"
CUSTOMERS = "curated.customers"
REGIONS = "curated.regions"

# Every join key is required even when it is not projected. A restricted key
# must not influence the cardinality of a readable result.
JOIN_KEYS = {
    ORDERS: ("order_id", "customer_id", "region"),
    RETURNS: ("order_id", "region"),
    CUSTOMERS: ("customer_id", "region"),
    REGIONS: ("region_name",),
}
DIMENSIONS = {
    "order_id": ((ORDERS, "order_id"),),
    "category": ((ORDERS, "category"),),
    "region": ((ORDERS, "region"),),
    "segment": ((CUSTOMERS, "segment"),),
    "country": ((REGIONS, "country"),),
}
RETAIL_VIEWS = {
    "curated.order_facts": ("order", {
        **DIMENSIONS,
        "order_date": ((ORDERS, "order_date"),),
        "order_amount": ((ORDERS, "order_amount"),),
        "refund_amount": ((RETURNS, "refund_amount"),),
        "net_amount": ((ORDERS, "order_amount"), (RETURNS, "refund_amount")),
        "returned_flag": ((RETURNS, "order_id"),),
        "return_count": ((RETURNS, "order_id"),),
    }),
    "curated.return_facts": ("return_event", {
        **DIMENSIONS,
        "return_id": ((RETURNS, "return_id"),),
        "return_date": ((RETURNS, "return_date"),),
        "reason": ((RETURNS, "reason"),),
        "refund_amount": ((RETURNS, "refund_amount"),),
    }),
}


def sources_allowed(datasets, row_scopes):
    """Only use source datasets already authorized for this actor and workspace."""
    if not JOIN_KEYS.keys() <= datasets.keys():
        return False
    if row_scopes:
        region = row_scopes.get("region")
        if region is None:
            return False
        for source in JOIN_KEYS:
            scope_column = datasets[source].get("row_scope_column")
            permitted_columns = {"region", "region_name"} if source == REGIONS else {"region"}
            if scope_column not in permitted_columns or row_scopes.get(scope_column) != region:
                return False
    return all(set(keys) <= _readable_columns(datasets[source]) for source, keys in JOIN_KEYS.items())


def _readable_columns(dataset):
    return {column["name"] for column in dataset["columns"] if not column["pii"]}


def governed_views(datasets, row_scopes):
    if not RETAIL_VIEWS.keys() & datasets.keys():
        return datasets
    allowed = sources_allowed(datasets, row_scopes)
    readable = {source: _readable_columns(datasets[source]) for source in JOIN_KEYS} if allowed else {}
    result = {}
    for key, dataset in datasets.items():
        if key not in RETAIL_VIEWS:
            result[key] = dataset
            continue
        if not allowed or (row_scopes and dataset.get("row_scope_column") != "region"):
            continue
        grain, fields = RETAIL_VIEWS[key]
        secured = deepcopy(dataset)
        for column in secured["columns"]:
            lineage = fields.get(column["name"])
            if not lineage or any(field not in readable[source] for source, field in lineage):
                column["pii"] = True
        if "region" not in _readable_columns(secured):
            continue
        secured["row_grain"] = grain
        secured["source_objects"] = list(JOIN_KEYS)
        secured["source_dataset_ids"] = [datasets[source]["dataset_id"] for source in JOIN_KEYS]
        result[key] = secured
    return result


def reviewed_views(datasets, row_scopes):
    """Propagate source policy through verified, single-source Curator views."""
    result = {}
    for key, dataset in datasets.items():
        view = dataset.get("reviewed_view")
        if not view:
            result[key] = dataset
            continue
        source = datasets.get(view["source"])
        if not source:
            continue
        scope = source.get("row_scope_column")
        if row_scopes and scope and (
            scope not in view["group_by"] or dataset.get("row_scope_column") != scope
        ):
            continue
        secured = deepcopy(dataset)
        readable = _readable_columns(source)
        for column in secured["columns"]:
            output = column["name"]
            original = output if output in view["group_by"] else view["metrics"].get(output)
            if original not in readable:
                column["pii"] = True
        visible = _readable_columns(secured)
        if not set(view["group_by"]) <= visible or (scope and row_scopes and scope not in visible):
            continue
        secured["reviewed_view"] = {
            "source": view["source"],
            "group_by": view["group_by"],
            "metrics": [name for name in view["metrics"] if name in visible],
        }
        secured["source_objects"] = [source["id"], *source.get("source_objects", [])]
        secured["source_dataset_ids"] = [source["dataset_id"], *source.get("source_dataset_ids", [])]
        result[key] = secured
    return result
