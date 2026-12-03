"""Synapse Spark notebook body. The deployment compiler prepends model.py and a parameter cell."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import requests
from notebookutils import mssparkutils
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType


def abfs(container, path):
    return f"abfss://{container}@{lake_account}.dfs.core.windows.net/{path}"


def storage(method, path, **kwargs):
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = "Bearer " + mssparkutils.credentials.getToken("Storage")
    headers["x-ms-version"] = "2021-12-02"
    return requests.request(method, f"https://{lake_account}.blob.core.windows.net/{path}",
                            headers=headers, timeout=(5, 60), **kwargs)


def get_json(path):
    response = storage("GET", path)
    response.raise_for_status()
    return response.json()


def create_blob(path, payload):
    response = storage("PUT", path, data=payload,
                       headers={"x-ms-blob-type": "BlockBlob", "If-None-Match": "*"})
    if response.status_code == 412:
        return
    response.raise_for_status()


def put_json(path, value):
    create_blob(path, json.dumps(value, allow_nan=False, sort_keys=True).encode())


def seed(name):
    return spark.read.parquet(abfs("retail", f"seed/v1/{name}.parquet"))


def train_job(request):
    import mlflow.pyfunc
    import pandas as pd
    from mlflow.models import infer_signature

    orders = seed("orders")
    returns = seed("returns").select("order_id").distinct().withColumn("returned_flag", F.lit(1))
    labeled = orders.join(returns, "order_id", "left").fillna(0, subset=["returned_flag"])
    month = "2026-11-01" if request["operation"] == "retrain" else "2026-10-01"
    end = "2026-12-01" if request["operation"] == "retrain" else "2026-11-01"

    def rows(df):
        sample = df.orderBy("order_id").select(*FEATURES, "returned_flag").limit(50001).collect()
        if len(sample) > 50000:
            raise ValueError("Training population exceeds notebook limit")
        return [entry.asDict() for entry in sample]

    training = rows(labeled.where(F.col("order_date") < F.lit(month)))
    validation = rows(labeled.where((F.col("order_date") >= F.lit(month)) & (F.col("order_date") < F.lit(end))))
    model, evaluate = train(training)
    metrics = evaluate(validation)

    class ReturnRisk(mlflow.pyfunc.PythonModel):
        def predict(self, context, model_input, params=None):
            return pd.DataFrame({"return_probability": [
                predict_probability(item, model) for item in model_input.to_dict(orient="records")
            ]})

    sample = pd.DataFrame([{name: training[0][name] for name in FEATURES}])
    wrapper = ReturnRisk()
    signed = infer_signature(sample, wrapper.predict(None, sample))
    base = f"artifacts/return_risk/{job_id}/{source_run_id}"
    with TemporaryDirectory() as directory:
        local = Path(directory) / "mlflow"
        mlflow.pyfunc.save_model(
            str(local), python_model=wrapper, signature=signed, input_example=sample,
            pip_requirements=[f"mlflow=={mlflow.__version__}", f"pandas=={pd.__version__}"],
        )
        for file in local.rglob("*"):
            if file.is_file():
                create_blob(f"{base}/mlflow/{file.relative_to(local).as_posix()}", file.read_bytes())
    model_path = f"{base}/portable.json"
    put_json(model_path, model)
    return {
        "model_id": f"{workspace_id}/models/return_risk", "model_version": job_id,
        "trained_at": datetime.now(timezone.utc).isoformat(), "signature": SIGNATURE,
        "model_path": model_path, "mlflow_uri": f"wasbs://artifacts@{lake_account}.blob.core.windows.net/{base.split('/', 1)[1]}/mlflow",
        "baseline": distribution(training), "metrics": metrics, "training_rows": len(training),
        "training_end_exclusive": month, "holdout_end_exclusive": end,
    }


def scoring_job(request):
    params = request["parameters"]
    version = params["model_version"]
    manifest = get_json(f"work/models/{version}")
    model = get_json(manifest["model_path"])
    orders = seed("orders").select("order_id", *FEATURES)
    if params["dataset"] == "curated.orders_nov":
        orders = seed("orders").where(F.col("order_date").between("2026-11-01", "2026-11-30")).select("order_id", *FEATURES)
    if params["regions"] != ["*"]:
        orders = orders.where(F.col("region").isin(params["regions"]))

    if request["operation"] == "drift":
        bucket = sum((F.col("order_amount") >= value).cast("int") for value in AMOUNT_BINS)
        observed = {}
        for name in FEATURES:
            col = bucket.cast("string") if name == "order_amount" else F.col(name)
            observed[name] = {item.bucket: item["count"] for item in orders.groupBy(col.alias("bucket")).count().collect()}
        psi = {name: population_stability(manifest["baseline"][name], observed[name]) for name in FEATURES}
        return {"model_version": version, "psi": psi, "threshold": 0.25,
                "drift_detected": any(value >= 0.25 for value in psi.values()),
                "observed_rows": sum(observed["category"].values())}

    def score(category, region, amount):
        exponent = model["intercept"] + model["amount_coef"] * (amount - model["amount_mean"]) / model["amount_scale"]
        exponent += model["category_coefs"].get(category, 0) + model["region_coefs"].get(region, 0)
        from math import exp
        return 1 / (1 + exp(-max(-700, min(700, exponent))))

    scores = orders.select("order_id", "region",
                           F.udf(score, DoubleType())(*FEATURES).alias("return_probability"))
    path = f"jobs/{job_id}/{source_run_id}/scores"
    # Dedicated attempt output is invisible until the successful run is finalized.
    scores.write.mode("overwrite").parquet(abfs("work", path))
    return {"model_version": version, "row_count": scores.count(), "result_path": f"work/{path}"}


def cluster_job(request):
    from pyspark.ml.clustering import KMeans
    from pyspark.ml.linalg import Vectors

    items = get_json(f"work/curator_inputs/{request['parameters']['input_id']}")["items"]
    vectors = [tuple(row["embedding"]) for row in items]
    k = min(8, max(1, int(len(items) ** 0.5)), len(set(vectors)))
    if k <= 1:
        return {"clusters": [[row["id"] for row in items]] if items else []}
    data = spark.createDataFrame([(row["id"], Vectors.dense(vector)) for row, vector in zip(items, vectors)],
                                 ["id", "features"])
    model = KMeans(k=k, seed=57, maxIter=30).fit(data)
    clusters = {}
    for row in model.transform(data).select("id", "prediction").collect():
        clusters.setdefault(row.prediction, []).append(row.id)
    return {"clusters": sorted(sorted(ids) for ids in clusters.values())}


def execute():
    assert str(UUID(job_id)) == job_id and str(UUID(source_run_id)) == source_run_id
    assert lake_account.isalnum()
    request = get_json(f"work/requests/{job_id}")["request"]
    assert request["workspace_id"] == workspace_id and request["job_id"] == job_id
    operation = request["operation"]
    if operation in {"train", "retrain"}:
        output = train_job(request)
    elif operation == "curator_cluster":
        output = cluster_job(request)
    elif operation in {"batch_score", "rescore", "drift"}:
        output = scoring_job(request)
    else:
        raise ValueError("Unsupported operation")
    output.update(job_id=job_id, source_run_id=source_run_id, workspace_id=workspace_id,
                  actor=request["actor"], correlation_id=request["correlation_id"], operation=operation)
    put_json(f"work/jobs/{job_id}/{source_run_id}/result.json", output)
    mssparkutils.notebook.exit(json.dumps({"job_id": job_id, "source_run_id": source_run_id}))


execute()
