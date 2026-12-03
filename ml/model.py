"""Portable classifier, holdout metrics, and population-stability calculations."""
import math

SIGNATURE = {
    "inputs": {"category": "string", "region": "string", "order_amount": "number"},
    "outputs": {"return_probability": "number"},
}
AMOUNT_BINS = [250, 500, 750, 1000, 1500]
FEATURES = ["category", "region", "order_amount"]


def features(row, model):
    return ([(row["order_amount"] - model["amount_mean"]) / model["amount_scale"]]
            + [float(row["category"] == name) for name in model["category_coefs"]]
            + [float(row["region"] == name) for name in model["region_coefs"]])


def predict_probability(row, model):
    score = (model["intercept"] + model["amount_coef"] * (row["order_amount"] - model["amount_mean"]) / model["amount_scale"]
             + model["category_coefs"].get(row["category"], 0) + model["region_coefs"].get(row["region"], 0))
    return 1 / (1 + math.exp(-max(-700, min(700, score))))


def amount_bucket(value):
    return str(sum(value >= bound for bound in AMOUNT_BINS))


def distribution(rows):
    from collections import Counter
    return {
        "category": dict(Counter(row["category"] for row in rows)),
        "region": dict(Counter(row["region"] for row in rows)),
        "order_amount": dict(Counter(amount_bucket(row["order_amount"]) for row in rows)),
    }


def population_stability(baseline, observed):
    keys = baseline.keys() | observed.keys()
    if not keys or not sum(baseline.values()) or not sum(observed.values()):
        raise ValueError("Drift requires nonempty baseline and observed populations")
    # Laplace smoothing keeps new or missing categories finite.
    n, m = sum(baseline.values()) + len(keys), sum(observed.values()) + len(keys)
    p = [(baseline.get(key, 0) + 1) / n for key in sorted(keys)]
    q = [(observed.get(key, 0) + 1) / m for key in sorted(keys)]
    return sum((a - b) * math.log(a / b) for a, b in zip(p, q))


def train(rows):
    from statistics import fmean, pstdev
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

    labels = [row["returned_flag"] for row in rows]
    if len(rows) < 40 or not {0, 1} <= set(labels):
        raise ValueError("Training requires at least 40 labeled rows across both classes")
    model = {
        "amount_mean": fmean(row["order_amount"] for row in rows),
        "amount_scale": pstdev(row["order_amount"] for row in rows) or 1.0,
        "category_coefs": dict.fromkeys(sorted({row["category"] for row in rows}), 0.0),
        "region_coefs": dict.fromkeys(sorted({row["region"] for row in rows}), 0.0),
    }
    fit = LogisticRegression(random_state=57, max_iter=300).fit([features(row, model) for row in rows], labels)
    coef = [float(value) for value in fit.coef_[0]]
    model.update(intercept=float(fit.intercept_[0]), amount_coef=coef[0])
    split = 1 + len(model["category_coefs"])
    model["category_coefs"] = dict(zip(model["category_coefs"], coef[1:split]))
    model["region_coefs"] = dict(zip(model["region_coefs"], coef[split:]))

    def evaluate(holdout):
        truth = [row["returned_flag"] for row in holdout]
        scores = [predict_probability(row, model) for row in holdout]
        if len(set(truth)) != 2:
            raise ValueError("Temporal holdout must include both labels")
        return {
            "holdout_rows": len(truth), "roc_auc": float(roc_auc_score(truth, scores)),
            "average_precision": float(average_precision_score(truth, scores)),
            "brier": float(brier_score_loss(truth, scores)),
        }

    return model, evaluate
