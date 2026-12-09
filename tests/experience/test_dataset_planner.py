"""Dataset requests without a model: keyword rules pick tables and join keys; ML-prep sentences give target/exclusions."""
import pytest

from agent.dataset_planner import catalog_text, prep_options, rules_spec

SOURCES = [
    {"workspace": "chinook", "label": "Chinook", "table": "public.customer", "withheld": ["email"],
     "columns": [{"name": "customer_id", "type": "integer"}, {"name": "country", "type": "text"}]},
    {"workspace": "chinook", "label": "Chinook", "table": "public.invoice", "withheld": [],
     "columns": [{"name": "invoice_id", "type": "integer"}, {"name": "customer_id", "type": "integer"},
                 {"name": "total", "type": "numeric"}]},
    {"workspace": "worldbank", "label": "World Bank", "table": "public.population", "withheld": [],
     "columns": [{"name": "country_name", "type": "text"}, {"name": "population", "type": "bigint"}]},
]


def test_rules_join_on_shared_id_and_name():
    spec = rules_spec("combine customer and invoice from Chinook, called Customer Orders", SOURCES)
    assert spec["name"] == "Customer Orders"
    assert [i["table"] for i in spec["inputs"]] == ["public.customer", "public.invoice"]
    assert spec["inputs"][1]["join"] == {"how": "left", "on": [{"left": "customer.customer_id", "right": "customer_id"}]}


def test_rules_explain_when_no_shared_column_or_no_table():
    with pytest.raises(ValueError, match="shares no column"):
        rules_spec("combine customer with population", SOURCES)
    with pytest.raises(ValueError, match="which tables"):
        rules_spec("combine the things", SOURCES)


def test_catalog_text_lists_withheld_columns():
    text = catalog_text(SOURCES)
    assert "public.customer: customer_id:integer, country:text (withheld: email)" in text


def test_prep_options_target_and_exclusions():
    cols = ["customer_360_id", "total_invoice_amount", "population", "support_rep_id"]
    assert prep_options("prepare for ML predicting invoice amount without support rep id", cols) == {
        "target": "total_invoice_amount", "exclude": ["support_rep_id"], "asked": None}
    assert prep_options("prepare for ML predicting churn", cols)["asked"] == "churn"
