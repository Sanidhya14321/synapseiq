"""Datasets: spec validation and the ML recipe (pure), then combine / CSV / prepare against real PostgreSQL."""
import os
import uuid

import psycopg
import pytest

from backend.auth import PolicyError
from backend.datasets import Datasets, python_recipe

TABLES = {
    "public.customer": [("customer_id", "integer"), ("country", "character varying"), ("email", "character varying"),
                        ("support_rep_id", "integer")],
    "public.invoice": [("invoice_id", "integer"), ("customer_id", "integer"), ("total", "numeric"),
                       ("invoice_date", "timestamp without time zone")],
}


class StubSources:
    def __init__(self, tables=None, urls=None):
        self.settings = {"store": {"label": "Store", "pii": {"public.customer": ["email"]}},
                         "census": {"label": "Census", "pii": {}}}
        self.tables = tables or {"store": TABLES, "census": {"public.population": [("country", "text"), ("population", "bigint")]}}
        self.urls = urls or {}
        self.registered = []

    def columns(self, ws):
        return self.tables.get(ws, {})

    def url(self, ws):
        return self.urls[ws]

    def route_id(self, ws):
        return ws

    def register(self, actor, email, name, url, schemas, correlation, dataset=False, workspace=None):
        self.registered.append((name, schemas, dataset))
        self.settings[workspace] = {"label": name, "pii": {}}
        self.tables[workspace] = {}
        return {"workspace": workspace, "name": name}


def spec(**over):
    base = {"name": "Customer 360", "inputs": [
        {"alias": "c", "workspace": "store", "table": "public.customer", "columns": ["customer_id", "country"]},
        {"alias": "i", "workspace": "store", "table": "public.invoice",
         "aggregate": {"group_by": ["customer_id"], "metrics": [{"op": "sum", "column": "total", "as": "lifetime_value"}]},
         "join": {"how": "left", "on": [{"left": "c.customer_id", "right": "customer_id"}]}},
        {"alias": "p", "workspace": "census", "table": "public.population", "columns": ["country", "population"],
         "join": {"how": "left", "on": [{"left": "c.country", "right": "country"}]}}]}
    return {**base, **over}


def test_validate_builds_output_columns_and_surrogate_key():
    plan = Datasets(StubSources(), None, None, url="x").validate(spec(), {"store", "census"})
    assert [c["name"] for c in plan["columns"]] == ["customer_id", "country", "lifetime_value", "population"]
    assert plan["key"] == {"type": "surrogate", "name": "customer_360_id", "columns": ["customer_360_id"]}
    assert plan["inputs"][1]["kinds"]["lifetime_value"] == "numeric"


@pytest.mark.parametrize("change, code", [
    (lambda s: s["inputs"][0]["columns"].append("email"), "personal_data"),
    (lambda s: s["inputs"][2].update(workspace="elsewhere"), "not_owner"),
    (lambda s: s["inputs"][0].update(table="public.nope"), "unknown_table"),
    (lambda s: s["inputs"][1]["join"]["on"][0].update(left="c.email"), "invalid_spec"),
    (lambda s: s["inputs"][1]["aggregate"]["metrics"][0].update(op="median"), "invalid_spec"),
    (lambda s: s.update(name="x"), "invalid_name"),
    (lambda s: s["inputs"][0].update(filters=[{"column": "country", "op": "; drop", "value": 1}]), "invalid_spec"),
])
def test_validate_refuses_unsafe_or_wrong_specs(change, code):
    s = spec()
    change(s)
    with pytest.raises(PolicyError) as error:
        Datasets(StubSources(), None, None, url="x").validate(s, {"store", "census"})
    assert error.value.code == code


def test_union_maps_columns_and_adds_source():
    s = {"name": "All invoices", "combine": "union", "inputs": [
        {"alias": "a", "workspace": "store", "table": "public.invoice", "columns": ["invoice_id", "total"]},
        {"alias": "b", "workspace": "store", "table": "public.invoice", "columns": ["invoice_id", "total"]}]}
    plan = Datasets(StubSources(), None, None, url="x").validate(s, {"store"})
    assert [c["name"] for c in plan["columns"]] == ["invoice_id", "total", "source"]


def test_recipe_explains_each_column():
    profile = {"table": "ds_x.x", "rows": 100, "columns": [
        {"name": "x_id", "type": "bigint", "missing": 0, "distinct": 100, "primary_key": True},
        {"name": "lifetime_value", "type": "numeric", "missing": 0, "distinct": 90, "primary_key": False, "median": 37.6, "p1": 1, "p99": 49},
        {"name": "population", "type": "bigint", "missing": 8, "distinct": 20, "primary_key": False, "median": 1e7, "p1": 1e6, "p99": 3e8},
        {"name": "country", "type": "text", "missing": 0, "distinct": 24, "primary_key": False, "top": [["USA", 13], ["Canada", 8]]},
        {"name": "support_rep_id", "type": "integer", "missing": 0, "distinct": 3, "primary_key": False, "top": [[3, 21]]},
        {"name": "flag", "type": "boolean", "missing": 0, "distinct": 1, "primary_key": False},
        {"name": "notes", "type": "text", "missing": 70, "distinct": 30, "primary_key": False},
        {"name": "customer_id", "type": "integer", "missing": 0, "distinct": 100, "primary_key": False, "median": 50, "p1": 1, "p99": 99}]}
    r = Datasets.recipe(profile, target="lifetime_value")
    act = {c["name"]: c["action"] for c in r["columns"]}
    assert act == {"x_id": "keep_key", "lifetime_value": "target", "population": "numeric", "country": "category",
                   "support_rep_id": "category", "flag": "drop", "notes": "drop", "customer_id": "drop"}
    pop = next(c for c in r["columns"] if c["name"] == "population")
    assert pop["flag_missing"] and pop["impute"] == 1e7 and "median" in pop["why"]
    assert "split" in r["steps"][-1]
    with pytest.raises(PolicyError):
        Datasets.recipe(profile, target="nope")


def test_csv_type_inference():
    rows = [["1", "2.5", "yes", "2024-01-02", "x"], ["2", "", "no", "2024-02-03", "y"]]
    assert Datasets.infer(rows) == ["bigint", "numeric", "boolean", "date", "text"]


# --- against PostgreSQL ----------------------------------------------------------------------------------------
ADMIN = os.environ.get("SYNAPSEIQ_TEST_WAREHOUSE")


@pytest.fixture
def databases():
    if not ADMIN:
        pytest.skip("set SYNAPSEIQ_TEST_WAREHOUSE=postgresql://synapseiq@127.0.0.1:55432/postgres")
    tag = uuid.uuid4().hex[:8]
    names = {"store": f"siq_t_store_{tag}", "census": f"siq_t_census_{tag}", "derived": f"siq_t_derived_{tag}"}
    base = ADMIN.rsplit("/", 1)[0]
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        for n in ("store", "census"):
            conn.execute(f"CREATE DATABASE {names[n]}")
    with psycopg.connect(f"{base}/{names['store']}", autocommit=True) as c:
        c.execute("CREATE TABLE customer (customer_id int primary key, country text, email text, support_rep_id int)")
        c.execute("CREATE TABLE invoice (invoice_id int primary key, customer_id int, total numeric, invoice_date timestamp)")
        c.execute("INSERT INTO customer VALUES (1,'USA','a@x',3),(2,'USA','b@x',4),(3,'Canada','c@x',3),(4,'Atlantis','d@x',5)")
        c.execute("INSERT INTO invoice VALUES (1,1,10,'2024-01-01'),(2,1,5.5,'2024-02-01'),(3,2,7,'2024-03-01'),(4,3,1,'2024-04-01')")
    with psycopg.connect(f"{base}/{names['census']}", autocommit=True) as c:
        c.execute("CREATE TABLE population (country text, population bigint)")
        c.execute("INSERT INTO population VALUES ('USA', 330000000), ('Canada', 38000000)")
    urls = {k: f"{base}/{v}" for k, v in names.items()}
    yield urls
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        for n in names.values():
            conn.execute(f"DROP DATABASE IF EXISTS {n} WITH (FORCE)")


class MemoryStore:
    def __init__(self):
        self.rows = {}
        self.engine = self

    def connect(self):
        return self

    def transaction(self, space):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def record(self, conn, space, kind, id):
        found = self.rows.get((kind, id))
        return {"id": id, "data": found[1], "version": found[0]} if found else None

    def put(self, conn, space, kind, id, actor, cid, data, expected_version=None):
        version = self.rows.get((kind, id), (0, None))[0] + 1
        self.rows[(kind, id)] = (version, data)

    def records(self, space, kind, latest=True, limit=100):
        return [{"id": i, "data": d[1]} for (k, i), d in self.rows.items() if k == kind]


def test_combine_csv_and_prepare_end_to_end(databases):
    src = StubSources(tables={"store": {"public.customer": TABLES["public.customer"], "public.invoice": TABLES["public.invoice"]},
                              "census": {"public.population": [("country", "text"), ("population", "bigint")]}},
                      urls={"store": databases["store"], "census": databases["census"]})
    ds = Datasets(src, MemoryStore(), None, url=databases["derived"], reader_url=databases["derived"])
    preview = ds.preview(spec(), {"store", "census"})
    assert preview["row_count"] == 4
    assert preview["joins"][1]["matched"] == 3 and preview["joins"][1]["total"] == 4  # Atlantis has no census row
    made = ds.create(spec(), {"store", "census"}, "u1", "u1@x", "cid")
    assert made["dataset"]["rows"] == 4 and src.registered[-1][1] == ["ds_customer_360"]
    with psycopg.connect(databases["derived"]) as c:
        rows = c.execute("SELECT customer_360_id, customer_id, lifetime_value, population FROM ds_customer_360.customer_360 "
                         "ORDER BY customer_id").fetchall()
        assert [r[1] for r in rows] == [1, 2, 3, 4] and float(rows[0][2]) == 15.5 and rows[3][3] is None
        assert c.execute("SELECT count(*) FROM information_schema.columns WHERE table_schema='ds_customer_360' "
                         "AND column_name='email'").fetchone()[0] == 0  # personal data never copied
    with pytest.raises(PolicyError) as dup:
        ds.create(spec(), {"store", "census"}, "u1", "u1@x", "cid")
    assert dup.value.code == "dataset_exists"

    src.tables["customer_360"] = {"ds_customer_360.customer_360": [("customer_360_id", "bigint"), ("customer_id", "integer"),
        ("country", "text"), ("lifetime_value", "numeric"), ("population", "bigint")]}
    src.urls["customer_360"] = databases["derived"]
    profile = ds.profile("customer_360", "ds_customer_360.customer_360")
    recipe = ds.recipe(profile, target=None)
    out = ds.apply_recipe("customer_360", recipe, "u1", "cid")
    assert out["rows_after"] == 4 and out["train"] + out["test"] == 4
    assert "population_was_missing" in out["features"] and "country__usa" in out["features"]
    with psycopg.connect(databases["derived"]) as c:
        assert c.execute("SELECT count(*) FROM ds_customer_360.customer_360_ml WHERE population IS NULL").fetchone()[0] == 0
    code = python_recipe(out["recipe"])
    compile(code, "recipe.py", "exec")
    assert "def prepare" in code

    made = ds.import_csv("Regions", "Country,Region\nUSA,Americas\nCanada,Americas\n", None, "u1", "u1@x", "cid")
    assert made["dataset"]["rows"] == 2
    with psycopg.connect(databases["derived"]) as c:
        assert c.execute("SELECT regions_id, country FROM ds_regions.regions ORDER BY 1").fetchall() == [(1, "USA"), (2, "Canada")]


def test_infer_treats_missing_markers_as_empty():
    rows = [["39.1", "male", "2007"], ["NA", "NA", "2008"], ["", "n/a", "2009"], ["40.3", "female", "2007"]]
    assert Datasets.infer(rows) == ["numeric", "text", "bigint"]
