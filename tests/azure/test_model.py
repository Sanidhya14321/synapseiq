from datetime import date
import json
from pathlib import Path

from ml.model import distribution, population_stability, predict_probability, train
from synapse.retail import aggregates, generate

ROOT = Path(__file__).resolve().parents[2]


def test_reproducible_aggregate_fixture():
    result = aggregates(generate())
    assert result == json.loads((ROOT / "synapse/fixtures/retail-aggregates.json").read_text())
    assert result["counts"]["orders"] == 1200
    assert all(customer["email"].endswith("@example.invalid") for customer in generate()["customers"])


def test_temporal_training_portable_inference_and_drift():
    seed = generate()
    returned = {row["order_id"] for row in seed["returns"]}
    rows = [{**row, "returned_flag": int(row["order_id"] in returned)} for row in seed["orders"]]
    initial = [row for row in rows if row["order_date"] < date(2026, 10, 1)]
    validation = [row for row in rows if row["order_date"].month == 10]
    later = [row for row in rows if row["order_date"].month == 11]
    portable, evaluate = train(initial)
    assert evaluate(validation)["holdout_rows"] == 400
    assert 0.0 < predict_probability(validation[0], portable) < 1.0
    baseline = distribution(initial)["order_amount"]
    assert population_stability(baseline, baseline) == 0.0
    assert population_stability(baseline, distribution(later)["order_amount"]) > 0.25
