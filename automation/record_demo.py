"""Stage the two protected-view candidates the demo video rehearses (run inside automation.dev --exec)."""
from uuid import uuid4

import httpx

from automation.judge_proof import GROSS, NET, VIEW, WORKSPACE, Proof

SUMMARIES = {"judge-demo-gross": "Candidate A: net revenue = sum(order_amount) (gross, ignores refunds)",
             "judge-demo-net": "Candidate B: net revenue = sum(net_amount) (after refunds)"}

with httpx.Client(timeout=60, trust_env=False) as http:
    proof = Proof(http)
    for source, definition in (("judge-demo-gross", GROSS), ("judge-demo-net", NET)):
        proof.clients.save(WORKSPACE, "proposals", str(uuid4()), {
            "type": "view", "key": VIEW.split(".")[1], "status": "pending", "workspace_id": WORKSPACE,
            "source_run_id": proof.correlation, "correlation_id": proof.correlation, "source": source,
            "summary": SUMMARIES[source], "definition": definition}, proof.correlation)
    print("staged demo candidates")
