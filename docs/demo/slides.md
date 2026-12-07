---
marp: true
theme: default
size: 16:9
style: |
  section {
    background: #10141b;
    color: #f3f8fa;
    justify-content: flex-start;
    padding: 76px 90px;
    font: 35px/1.42 Arial, sans-serif;
  }
  section.lead { justify-content: center; }
  h1 { color: #97e6bf; font-size: 100px; letter-spacing: -4px; }
  h2 { color: #97e6bf; font-size: 53px; line-height: 1.12; margin: 0 0 30px; }
  section strong { color: #a9e8c8; }
  table { margin: 12px 0 20px; }
  table th, table td { border-color: #526372; color: #f3f8fa; padding: 14px 20px; }
  table tr, table tr:nth-child(2n) { background: #19222c; }
  section pre { background: #19222c; border: 1px solid #526372; color: #f3f8fa; padding: 18px; }
  section pre code, section pre span { color: #c2f0d7; }
---

<!-- _class: lead -->

# SynapseIQ

An analyst can use a newly published dataset immediately. An open MCP client loses access when the data is withdrawn.

Vibe-a-thon · Open Innovation

---

## The dataset is ready. The analyst is still waiting.

When a retail team publishes new returns data, the analyst needs a way to find it, ask for the right numbers, and show where the answer came from.

The data owner needs to keep the access policy in force as the catalog changes.

---

## What each Synapse does

**2nd Brain Labs Synapse CLI** generates the connector that Ask Synapse uses for tool discovery and execution.

**SynapseIQ** publishes the catalog, enforces role and row policy, and returns SQL and lineage for each answer.

**PostgreSQL** is the warehouse. The walkthrough runs on a synthetic local fixture; `make real-data` runs the same stack on real UCI Online Retail II records.

---

## One tool, two authorized answers

| Analyst | Visible regions | Returns | Total refunds |
| --- | --- | ---: | ---: |
| Retail analyst | North and South | 4 | 450 |
| South analyst | South | 3 | 330 |

The results match the source rows. After withdrawal, the same conversation asks for clarification and the generated connector executes no query.

---

## A definition has to pass before it stays

The Curator takes opted-in feedback, stages a definition or view, and asks a reviewer to approve it.

The fixture acceptance run caught a bad aggregate at **14/20**, down from **20/20** on the same targeted baseline. It rolled the candidate back and ran a **10/10** post-rollback verification slice.

---

## Reproduce the proof locally

```sh
bash automation/judge_demo.sh .synapseiq/judging-run 8150
```

The receipt ties the generated MCP requests to the answer's correlation ID. It also shows a pipeline request that reached the same connector and stopped for human approval.

Pilot question: How long does a newly published dataset take to reach its first correct and authorized answer?
