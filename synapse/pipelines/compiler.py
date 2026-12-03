"""Build Azure Synapse data-plane artifacts from deployment outputs."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOK = "nb_synapseiq_workload"
JOB_PIPELINE = "pl_spark_job"
SEED_PIPELINE = "pl_ingest_returns"


def expression(value):
    return {"type": "Expression", "value": value}


def web(name, url, audience, body, previous=None, ir=None):
    activity = {
        "name": name, "type": "WebActivity",
        "dependsOn": [{"activity": previous, "dependencyConditions": ["Succeeded"]}] if previous else [],
        "policy": {"timeout": "0.00:03:00", "retry": 3, "retryIntervalInSeconds": 10,
                   "secureInput": True, "secureOutput": True},
        "typeProperties": {"url": url, "method": "POST", "turnOffAsync": True,
                           "httpRequestTimeout": "00:02:00", "headers": {"Content-Type": "application/json"},
                           "authentication": {"type": "MSI", "resource": audience},
                           "body": expression(json.dumps(body, separators=(",", ":")))},
    }
    if ir:
        activity["typeProperties"]["connectVia"] = {"type": "IntegrationRuntimeReference", "referenceName": ir}
    return activity


def artifacts(workspace, lake, pool, notifier, audience, ir=None, curator=None, curator_audience=None, actor="synapse-workspace"):
    pool_ref = {"type": "BigDataPoolReference", "referenceName": pool}
    params = {"job_id": "", "source_run_id": "", "lake_account": lake, "workspace_id": workspace}

    def cell(source, metadata=None):
        return {"cell_type": "code", "source": source.splitlines(keepends=True),
                "metadata": metadata or {}, "outputs": [], "execution_count": None}

    notebooks = {NOTEBOOK: {
        "bigDataPool": pool_ref, "nbformat": 4, "nbformat_minor": 2,
        "metadata": {"kernelspec": {"name": "synapse_pyspark", "display_name": "Synapse PySpark", "language": "Python"},
                     "language_info": {"name": "python"}},
        "cells": [
            cell("".join(f"{name} = {value!r}\n" for name, value in params.items()), {"tags": ["parameters"]}),
            cell((ROOT / "ml/model.py").read_text()),
            cell((ROOT / "synapse/notebooks/workload.py").read_text()),
        ],
    }}
    job = {
        "name": "SparkWorkload", "type": "SynapseNotebook", "dependsOn": [],
        "policy": {"timeout": "0.01:00:00", "retry": 0, "secureInput": True, "secureOutput": True},
        "typeProperties": {
            "notebook": {"type": "NotebookReference", "referenceName": NOTEBOOK},
            "sparkPool": pool_ref,
            "parameters": {
                "job_id": {"value": expression("@pipeline().parameters.job_id"), "type": "string"},
                "source_run_id": {"value": expression("@pipeline().RunId"), "type": "string"},
            },
        },
    }
    job_done = web("PublishResult", notifier + "/api/job_complete", audience,
                   {"job_id": "@{pipeline().parameters.job_id}", "source_run_id": "@{pipeline().RunId}"},
                   "SparkWorkload", ir)
    base = {"workspace_id": workspace, "actor": actor,
            "source_run_id": "@{pipeline().RunId}", "correlation_id": "@{pipeline().RunId}"}
    update = {
        **base, "name": "returns_nov", "schema": "curated", "event_type": "dataset.published",
        "actor": "@{pipeline().parameters.actor}",
        "correlation_id": "@{if(empty(pipeline().parameters.correlation_id), pipeline().RunId, pipeline().parameters.correlation_id)}",
    }
    dataset_parameters = {
        "job_id": {"type": "String", "defaultValue": ""},
        "actor": {"type": "String", "defaultValue": actor},
        "correlation_id": {"type": "String", "defaultValue": ""},
    }
    dataset = web("LoadCurated", notifier + "/api/dataset", audience, update, ir=ir)
    notify = web("NotifyCopilot", notifier + "/api/catalog_notifier", audience, update, "LoadCurated", ir)
    drift = web("QueueDriftAfterPublication", notifier + "/api/scheduled_drift", audience,
                {**base, "model_version": ""}, "NotifyCopilot", ir)
    pipelines = {
        JOB_PIPELINE: {"parameters": {"job_id": {"type": "String"}}, "activities": [job, job_done]},
        SEED_PIPELINE: {"parameters": dataset_parameters, "activities": [dataset, notify, drift]},
    }
    removal = {**update, "event_type": "dataset.removed"}
    pipelines["pl_remove_returns"] = {"parameters": dataset_parameters, "activities": [
        web("RemoveCurated", notifier + "/api/dataset", audience, removal, ir=ir),
        web("NotifyRemoval", notifier + "/api/catalog_notifier", audience, removal, "RemoveCurated", ir),
    ]}
    triggers = {}
    if curator:
        body = {"workspace_id": workspace, "run_id": "@{pipeline().RunId}",
                "correlation_id": "@{pipeline().RunId}"}
        pipelines["pl_nightly_curator"] = {"activities": [
            web("RunCurator", curator + "/v1/runs", curator_audience, body, ir=ir)
        ]}
        triggers["tr_nightly_curator"] = daily("pl_nightly_curator", 2, 0)
        for workflow, hour in (("digest", 8), ("anomaly", 3)):
            name = f"pl_daily_{workflow}"
            pipelines[name] = {"activities": [
                web(f"Run{workflow.title()}", curator + "/v1/schedule", curator_audience,
                    {**body, "workflow": workflow}, ir=ir)
            ]}
            triggers[f"tr_daily_{workflow}"] = daily(name, hour, 0)
    return {"notebooks": notebooks, "pipelines": pipelines, "triggers": triggers}


def daily(pipeline, hour, minute):
    return {
        "type": "ScheduleTrigger",
        "typeProperties": {"recurrence": {
            "frequency": "Day", "interval": 1, "timeZone": "UTC", "startTime": "2026-01-01T00:00:00Z",
            "schedule": {"hours": [hour], "minutes": [minute]},
        }},
        "pipelines": [{"pipelineReference": {"type": "PipelineReference", "referenceName": pipeline}}],
    }
