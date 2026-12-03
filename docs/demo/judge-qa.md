# Judge Q&A

**Why use a dynamic MCP server?** A single catalog revision drives runtime tool discovery. It keeps policy consistent and removes a service deployment from ordinary onboarding.

**How does the system improve?** The Curator groups opted-in feedback and execution failures, proposes a missing definition or reviewed view, and runs the same golden suite before and after publishing. A web API or admin UI records each decision. A regression restores the last revision.

**What prevents data leakage?** The backend checks the workspace and tool grants for the authenticated actor, uses scoped database access, validates fallback SQL, excludes restricted columns, caps returned rows and records the decision. Azure identity and tenant controls require live verification for a specific deployment.

**Why is Synapse central?** Synapse runs data pipelines, SQL access and Spark jobs. The MCP interface lets other clients use the same catalog and runtime policy.

**What happens when an answer is wrong?** The user can inspect its sources or submit a correction. The verifier can retry within a bounded graph. The Curator can use the correction after the user opts in.

**What have you measured?** Cite the current fixture or live report by name. The fixture report measures the synthetic service path. State exact test counts, profile and version. Use a live pipeline timestamp for an Azure time-to-answer claim.

**Can it scale?** The backend uses shared transactional state and the heavy data processing stays in Synapse. Deployment sizing, checkpoint storage, network throughput and quotas require load testing for the target tenant.

**Who pays and why?** A data leadership team buys the governance and self-service layer, while its Azure consumption stays in its own subscription. Pilot adoption, query containment and recovered analyst time test that value.
