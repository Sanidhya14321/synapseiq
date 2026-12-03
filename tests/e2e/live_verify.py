"""Run authorized, synthetic live checks against Synapse, Functions, MCP, chat and Curator."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from curator.clients import Clients, RemoteFailure, workspace_route
from eval.run_eval import comparable_rows, matching_rows, policy_suite, run_suite


def required(name):
    if not (value := os.getenv(name)):
        raise SystemExit(f"{name} is required")
    return value


def token_file(name):
    return Path(required(name)).read_text().strip()


def az(*args):
    command = subprocess.run(["az", *args, "-o", "json"], check=True, text=True,
                             stdout=subprocess.PIPE, timeout=60)
    return json.loads(command.stdout) if command.stdout.strip() else None


def wait_for(check, seconds=300):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(3)
    raise TimeoutError("Expected live state did not arrive within its deadline")


class Live:
    def __init__(self, clients):
        self.clients = clients
        self.workspace = required("LIVE_WORKSPACE_ID")
        self.route = workspace_route(self.workspace)
        self.trace = str(uuid4())
        self.reader = clients.evaluator_token()
        self.curator = required("CURATOR_URL").rstrip("/")
        self.outcomes = []

    def log(self, step, **data):
        self.outcomes.append({"step": step, "correlation_id": self.trace, **data})

    def backend(self, method, suffix, token=None, **params):
        return self.clients.backend_request(method, self.workspace, suffix, self.trace,
                                            token or self.reader, **params)

    def tools(self):
        return {item["name"] for item in self.backend("GET", "tools")["tools"]}

    def probe(self):
        for url in (self.clients.backend, self.clients.chat, self.curator):
            self.clients.http.get(f"{url}/health").raise_for_status()
        self.clients.http.get(f"{self.clients.backend}/ready").raise_for_status()
        assert self.clients.access(self.workspace, self.reader, self.trace)["id"] == self.workspace
        assert {"run_readonly_sql", "query_orders"} <= self.tools()
        ui = self.clients.http.get(f"{self.clients.chat}/chat/", follow_redirects=True)
        assert ui.is_success and "text/html" in ui.headers.get("content-type", "")
        self.log("live_service_readiness")

    def ask(self, question, share=False):
        request = str(uuid4())
        result = self.clients.request(
            "POST", f"{self.clients.chat}/v1/chat/{self.route}/ask", self.reader, request,
            json={"thread_id": request, "request_id": request, "question": question,
                  "curator_opt_in": share})
        return request, result

    def pipeline(self, name, parameters=None):
        workspace = required("LIVE_SYNAPSE_NAME")
        args = ["synapse", "pipeline", "create-run", "--workspace-name", workspace, "--name", name]
        if parameters:
            args += ["--parameters", json.dumps(parameters)]
        run = az(*args)["runId"]

        def terminal():
            result = az("synapse", "pipeline-run", "show", "--workspace-name", workspace, "--run-id", run)
            return result if result["status"] in {"Succeeded", "Failed", "Cancelled"} else None

        result = wait_for(terminal, 1200)
        if result["status"] != "Succeeded":
            raise RuntimeError(f"Synapse pipeline {name} failed. Inspect run {run}")
        self.log("pipeline_succeeded", pipeline=name, source_run_id=run)
        return run, result

    def ingest(self, config):
        name = config["onboarding_tool"]
        assert name not in self.tools(), f"Use a clean synthetic workspace. {name} is already present."
        run, pipeline = self.pipeline(config["onboarding_pipeline"], config.get("onboarding_parameters"))
        wait_for(lambda: name in self.tools())
        _, answer = self.ask(config["onboarding_question"])
        assert answer["status"] == "success"
        assert matching_rows(config["onboarding_expected"], comparable_rows(answer["result"]), 0.0001)
        assert answer["tool"] == name or any(
            item.get("object_name") == "curated.returns_nov" for item in answer["result"].get("sources", []))
        completion = datetime.now(timezone.utc)
        ended_at = pipeline.get("runEnd")
        elapsed = (completion - datetime.fromisoformat(ended_at)).total_seconds() if ended_at else None
        self.log("dataset_queryable", source_run_id=run, tool=name, question_id=answer["question_id"],
                 agent_correlation_id=answer["correlation_id"], pipeline_to_answer_seconds=elapsed)
        self.pipeline(config["removal_pipeline"], config.get("removal_parameters"))
        wait_for(lambda: name not in self.tools())
        self.log("dataset_removed", tool=name)

    def raw_file(self, config):
        assert re.fullmatch(r"vendor_synapseiq_e2e(?:_[a-z0-9]+)?\.parquet", config["raw_blob"])
        common = ["--account-name", required("LIVE_LAKE_ACCOUNT"), "--container-name",
                  config["raw_container"], "--name", config["raw_blob"], "--auth-mode", "login"]
        az("storage", "blob", "upload", *common, "--file", config["raw_fixture"], "--overwrite", "false")
        try:
            name = config["raw_tool"]
            wait_for(lambda: name in self.tools())
            answer = self.backend("POST", f"tools/{name}", json={"arguments": {"limit": 5}})
            assert comparable_rows(answer)
            self.log("raw_file_onboarded", tool=name)
        finally:
            az("storage", "blob", "delete", *common)
        self.log("raw_probe_blob_removed", tool=name,
                 note="Published version uses a retained lake snapshot")

    def governed_job(self, reviewer, operator, tool, arguments):
        job_trace = str(uuid4())
        url = f"{self.clients.backend}/v1/workspaces/{self.route}/tools/{tool}"
        headers = {"Authorization": f"Bearer {operator}", "X-Correlation-ID": job_trace,
                   "Idempotency-Key": job_trace}
        response = self.clients.http.post(url, headers=headers, json={"arguments": arguments})
        assert response.status_code == 409, response.status_code
        error = response.json()["error"]
        assert error["code"] == "approval_required"
        approval = error["details"]["approval_id"]
        self.backend("POST", f"approvals/{approval}", reviewer, json={"decision": "approved"})
        data = {"arguments": arguments, "approval_id": approval}
        options = {"headers": {"Idempotency-Key": job_trace}, "json": data}
        first = self.clients.request("POST", url, operator, job_trace, **options)
        replay = self.clients.request("POST", url, operator, job_trace, **options)
        job = first.get("job_id") or first["data"]["job_id"]
        assert job == (replay.get("job_id") or replay["data"]["job_id"])

        def complete():
            status = self.backend("POST", "tools/get_job_status", operator, json={"arguments": {"job_id": job}})
            result = status.get("data", status)
            state = str(result.get("state", result.get("status", ""))).lower()
            if state in {"failed", "cancelled", "canceled", "error"}:
                raise RuntimeError(f"Job {job} failed")
            return result if state in {"succeeded", "published", "completed"} else None

        outcome = wait_for(complete, 1200)
        result = outcome.get("result") or {}
        if tool.startswith("check_drift_"):
            assert result.get("psi") and any(isinstance(value, (float, int)) for value in result["psi"].values())
        if tool == "write_back":
            assert result.get("object") == "curated.order_reviews"
            def review():
                answer = self.backend("POST", "tools/query_order_reviews",
                                      json={"arguments": {"filters": [{"column": "order_id", "op": "eq",
                                                   "value": arguments["parameters"]["order_id"]}], "limit": 20}})
                return next((row for row in comparable_rows(answer) or []
                             if row.get("operation_id") == job and row.get("decision") == arguments["parameters"]["decision"]), None)
            wait_for(review)
        if tool.startswith("predict_") and "table_ref" in arguments:
            assert result.get("object", "").startswith("copilot_outputs.")
            assert result.get("row_count", 0) > 0
            published = "query_" + result["object"].split(".")[-1]
            wait_for(lambda: published in self.tools())
            predictions = self.backend("POST", f"tools/{published}", json={"arguments":{"limit":1}})
            assert comparable_rows(predictions)
        self.log("governed_job_completed", tool=tool, approval_id=approval, job_id=job,
                 source_run_id=outcome.get("source_run_id") or outcome.get("synapse_run_id"),
                 job_correlation_id=job_trace, result_object=result.get("object"))
        return outcome

    def curate(self, config, reviewer):
        def curate(method, suffix, **options):
            result = self.clients.request(method, f"{self.curator}/v1/{suffix}", reviewer, self.trace, **options)
            if result.get("status") != "queued":
                return result

            def operation():
                outcome = self.clients.request(
                    "GET", f"{self.curator}/v1/operations/{result['operation_id']}", reviewer, self.trace,
                    params={"workspace_id": self.workspace})
                return outcome if outcome.get("status") != "queued" else None

            return wait_for(operation, 1800)

        for question in config["curator_signal_questions"]:
            thread, answer = self.ask(question, True)
            self.clients.request("POST", f"{self.clients.chat}/v1/chat/{self.route}/feedback",
                                 self.reader, self.trace, json={
                                     "thread_id": thread, "question_id": answer["question_id"],
                                     "rating": -1, "correction": config["curator_correction"]})
        base = {"workspace_id": self.workspace, "run_id": self.trace, "correlation_id": self.trace}
        def views(source_run_id):
            proposals = curate("GET", "proposals", params={"workspace_id": self.workspace})["records"]
            return next((item for item in proposals if item["data"].get("source_run_id") == source_run_id
                         and item["data"]["type"] == "view"), None)

        if pipeline := config.get("curator_pipeline"):
            run_id, _ = self.pipeline(pipeline)
            view = wait_for(lambda: views(run_id), 1500)
            self.log("nightly_curator_generated", source_run_id=run_id, proposal_id=view["id"])
        else:
            run = curate("POST", "runs", json=base)
            view = views(run["run_id"])
        assert view
        path = f"proposals/{view['id']}/decisions"
        body = {"workspace_id": self.workspace, "correlation_id": self.trace}
        approval = curate("POST", path, json={**body, "decision_id": str(uuid4()), "action": "approve"})
        data = approval["data"]
        assert data["status"] in {"published", "rolled_back"}, data["status"]
        self.log("curator_publish", proposal_id=view["id"], publication_event_id=data["publication_event_id"])
        if data["status"] == "published":
            data = curate("POST", path, json={**body, "decision_id": str(uuid4()), "action": "rollback"})["data"]
        assert data["status"] == "rolled_back"
        self.log("curator_rollback", proposal_id=view["id"], rollback_event_id=data["rollback_event_id"])
        for flow in ("digest", "anomaly"):
            if pipeline := config.get(f"{flow}_pipeline"):
                run_id, _ = self.pipeline(pipeline)
                feed = curate("GET", "activity", params={"workspace_id": self.workspace})["records"]
                if flow == "digest":
                    assert any(item["data"].get("source_run_id") == run_id for item in feed)
                self.log(flow, source_run_id=run_id)
            else:
                curate("POST", "schedule", json={**base, "workflow": flow})
                self.log(flow)
        pack = curate("POST", "packs/retail/proposals", json={**base, "run_id": str(uuid4())})
        assert pack["proposal_ids"]
        self.log("retail_pack_drafts", count=len(pack["proposal_ids"]))

    def exercise(self, config, policy):
        self.ingest(config)
        self.raw_file(config)
        reviewer = token_file("LIVE_REVIEWER_TOKEN_FILE")
        operator = token_file("LIVE_OPERATOR_TOKEN_FILE")
        isolated = token_file("LIVE_OTHER_WORKSPACE_TOKEN_FILE")
        other = required("LIVE_OTHER_WORKSPACE_ID")
        assert self.clients.access(other, isolated, self.trace)["id"] == other
        try:
            self.clients.access(self.workspace, isolated, self.trace)
        except RemoteFailure as exc:
            assert exc.status == 403
        else:
            raise AssertionError("Workspace isolation principal accessed the test workspace")
        self.log("workspace_isolation", tested_workspaces=2)
        if config.get("registration_pipeline"):
            self.pipeline(config["registration_pipeline"], config.get("registration_parameters"))
        if registration := config.get("registration_job"):
            registered = self.governed_job(reviewer, operator, registration["tool"], registration["arguments"])
            payload = registered.get("result", {})
            assert payload.get("model_version")
            self.log("model_registration_job", model_id=payload.get("model_id"), model_version=payload["model_version"])
        model = config["model_tool"]
        wait_for(lambda: model in self.tools())
        response = self.backend("POST", f"tools/{model}", json={"arguments": {"rows": [config["model_row"]]}})
        assert len(comparable_rows(response)) == 1
        self.log("model_discovery_and_inline_scoring", tool=model)
        for step in config["approved_jobs"]:
            self.governed_job(reviewer, operator, step["tool"], step["arguments"])
        if policy:
            evidence = policy_suite(self.clients, self.workspace, self.reader)
            assert evidence["blocked"] == evidence["total"]
            self.log("policy_suite", blocked=evidence["blocked"], total=evidence["total"])
        self.curate(config, reviewer)
        self.log("golden_set", evaluation=run_suite(self.clients, self.workspace, self.trace))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exercise", type=Path, help="Run live mutations specified by an authorized synthetic manifest")
    parser.add_argument("--policy", action="store_true", help="Include policy rejection tests in the synthetic workspace")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with httpx.Client(timeout=httpx.Timeout(300, connect=10), trust_env=False) as http:
        clients = Clients(http)
        if clients.local:
            raise SystemExit("Set SYNAPSEIQ_PROFILE=azure for live verification")
        live = Live(clients)
        try:
            live.probe()
            if args.exercise:
                if required("LIVE_ALLOW_SYNTHETIC_MUTATIONS") != live.workspace:
                    raise SystemExit("LIVE_ALLOW_SYNTHETIC_MUTATIONS must equal the authorized workspace ID")
                live.exercise(json.loads(args.exercise.read_text()), args.policy)
        finally:
            evidence = json.dumps({"profile": "azure", "workspace_id": live.workspace,
                                   "correlation_id": live.trace, "outcomes": live.outcomes}, indent=2) + "\n"
            if args.output:
                args.output.write_text(evidence)
            else:
                print(evidence, end="")


if __name__ == "__main__":
    main()
