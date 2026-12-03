"""Optionally mirror a registered SynapseIQ MLflow artifact into an existing Azure ML workspace."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from azure.ai.ml import MLClient
from azure.ai.ml.entities import Model
from azure.core.exceptions import ResourceNotFoundError
from azure.identity import AzureCliCredential
from azure.storage.blob import BlobServiceClient


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lake", required=True)
    parser.add_argument("--version", type=UUID, required=True)
    parser.add_argument("--subscription", required=True)
    parser.add_argument("--group", required=True)
    parser.add_argument("--ml-workspace", required=True)
    args = parser.parse_args()
    if not args.lake.isalnum():
        parser.error("Expected an Azure Storage account name")
    version = str(args.version)
    credential = AzureCliCredential()
    blobs = BlobServiceClient(f"https://{args.lake}.blob.core.windows.net", credential)
    registered = json.loads(blobs.get_blob_client("state", f"models/{version}").download_blob().readall())
    if registered.get("model_version") != version or not registered["model_id"].endswith("/models/return_risk"):
        raise SystemExit("Model version does not match the authoritative manifest")
    run = str(UUID(registered["source_run_id"]))
    prefix = f"return_risk/{version}/{run}/mlflow/"
    client = MLClient(credential, args.subscription, args.group, args.ml_workspace)
    name = "synapseiq-return-risk"
    tags = {"synapseiq_source_run": run, "synapseiq_model_id": registered["model_id"]}

    try:
        model = client.models.get(name, version)
    except ResourceNotFoundError:
        with TemporaryDirectory() as directory:
            container = blobs.get_container_client("artifacts")
            for entry in container.list_blobs(name_starts_with=prefix):
                target = Path(directory, entry.name.removeprefix(prefix)).resolve()
                if not target.is_relative_to(directory):
                    raise SystemExit("Invalid MLflow artifact path")
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("wb") as stream:
                    container.get_blob_client(entry.name).download_blob().readinto(stream)
            if not (Path(directory) / "MLmodel").is_file():
                raise SystemExit("MLflow signature export missing")
            client.models.create_or_update(Model(name=name, version=version, type="mlflow_model", path=directory, tags=tags))
        model = client.models.get(name, version)
    if any((model.tags or {}).get(key) != value for key, value in tags.items()):
        raise SystemExit("Azure ML version exists with different provenance")
    print(f"Verified Azure ML model {name} version {version}")


if __name__ == "__main__":
    main()
