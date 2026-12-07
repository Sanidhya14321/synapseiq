# Product and pilot

> **Note (7 December 2026):** this page records the original Azure-based proposal. Azure Synapse, Spark, Functions and Bicep were removed in `6ccd8bd`; the warehouse is now PostgreSQL (`backend/warehouse.py`) and the agent reads through the 2nd Brain Labs Synapse-generated server. Rows that mention Azure describe that earlier design; see [architecture](architecture.md) for the current one.

## Customer and offer

SynapseIQ targets enterprise analytics teams already running Azure Synapse. Retail is the initial vertical because returns, refund timing and product risk make business vocabulary and model drift visible in a five-minute workflow. The buyer is a data or analytics executive. The daily users are analysts and ML operators. A governance lead owns access and publication requirements.

| Subscription hypothesis | Indicative price | Package |
| --- | ---: | --- |
| Starter | $499/month | One workspace, 25 seats, 50 datasets and baseline controls |
| Team | $1,999/month | Three workspaces, 150 seats, ML tools and Curator |
| Enterprise | From $50,000/year | Larger deployments, private networking, SSO, enhanced support and contracting |

Customers pay their Azure usage. Additional implementation services, premium connectors and implementation partners are possible revenue streams. The indicative Team annual license is $23,988. An illustrative customer with 20 analysts saving four hours per week at $40/hour would save $166,400 in labor capacity annually, about 6.9 times the license before implementation, Azure and operating costs. That calculation is a scenario. Pricing, gross margin, and realized savings require customer evidence.

## Go-to-market

1. Recruit three to five Synapse design partners with a governed retail or operations dataset and a named business steward. Time their current onboarding and repeated analyst tasks before measuring the pilot.
2. Qualify an Azure Marketplace managed-application listing, deployment pattern, support terms and billing. Work with the partner and procurement teams to check co-sell and Azure consumption commitment eligibility for the actual offer.
3. Grow through a documented MCP integration surface and partner-led installs. Validate Fabric access and semantics before expanding the supported platform list.
4. Offer versioned sector packs with explicit source requirements, steward review, held-out evaluation and rollback. Pack exchange requires consent, ownership and contracting.

Product positioning centers on event-driven Synapse onboarding, governed model jobs, visible execution, and a reviewed improvement loop. Compare existing vendor capabilities in each pilot against the customer’s deployed product and configuration.

## Cost assumptions

The proposal estimates roughly $50–60 in hackathon infrastructure given a few GB of scanned data, 15 dedicated SQL pool hours, 10 Spark node-hours, two million LLM tokens, and light hosting. Its illustrative monthly production ranges are $200–800 for incremental Synapse, $300–1,000 for model usage and about $100 for hosting. Private networking, Postgres, logging, role administration and support need their own budget lines. Use Azure billing exports for a measured estimate in the authorized tenant. Rates and quotas depend on region and SKU.

## Partner and marketplace readiness

The repository supplies an architecture diagram, service boundaries, guided setup, deployment assets, an operator smoke harness, a synthetic demo and a downloadable Power BI project path. A submission needs a publisher account, offer paperwork, verified deployment/upgrade/uninstall, networking and identity review, a support contact and signed pilot evidence. Partner outreach, customer interviews, co-sell eligibility, legal or compliance review, demo recording and external submission require their respective owners and authorization.

## Competitive evaluation

| Alternative in the buyer’s environment | Compare during the pilot |
| --- | --- |
| Microsoft Fabric and Power BI copilots | Time to bring in a newly published Synapse asset, job approval evidence, semantic revisions and portability. |
| Databricks AI/BI Genie | Warehouse coverage in the customer’s estate, catalog onboarding effort and support for the deployed model workflow. |
| Existing dashboards and ad-hoc text-to-SQL | Coverage of unplanned questions, access controls, verified business definitions, repeatability and maintenance cost. |
| In-house assistants | Engineering time per new dataset, policy auditability, rollback drills and ongoing ownership. |
