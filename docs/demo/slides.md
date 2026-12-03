---
marp: true
theme: default
size: 16:9
---

# SynapseIQ

Governed data and ML operations in conversation

Azure Synapse · MCP · LangGraph

---

## The onboarding bottleneck

A pipeline can publish a table before an analyst has a governed way to discover and use it.

- Dataset owners describe it again in downstream tools.
- Analysts wait for answers or ask engineers for SQL.
- Model teams maintain another access and approval workflow.

---

## One discovery and execution path

**Synapse pipelines and model jobs**  
Publish versioned data and authenticated catalog events.

**Governed MCP**  
Builds typed dataset and model tools from the catalog.

**Chainlit and LangGraph**  
Show the answer, SQL, lineage and any approval required.

---

## Demo

1. Publish a dataset and discover its tool.
2. Switch to the South analyst and verify row scope.
3. Request a governed model job and review the approval.
4. Publish a Curator proposal and compare evaluation results.

Use the report for the environment demonstrated.

---

## The improvement loop

Opted-in failures → recurring questions → reviewed semantic changes → published revision → held-out execution tests

A regression restores the previous revision.

---

## Retail design partners

Start with returns, refund definitions and model drift.

Measure onboarding time, execution accuracy, approval coverage and recovered analyst effort. Use the results to qualify the offer, partner model and expansion into Fabric.
