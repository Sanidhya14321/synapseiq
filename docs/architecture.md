# Architecture

```mermaid
flowchart LR
  subgraph Azure
    Lake[ADLS Gen2]
    Pipe[Synapse pipelines]
    SQL[Synapse SQL and reviewed views]
    Spark[Synapse Spark and model registry]
    Function[Azure Functions]
    Lake -->|Blob events| Function
    Lake --> SQL
    Pipe --> SQL
    Pipe -->|Authenticated Web Activity| Function
    Pipe --> Spark
    Spark -->|Model, drift and job outputs| Function
  end
  Function -->|Stable catalog events| MCP[Governed MCP and REST]
  MCP -->|Scoped catalog and delegated reads| SQL
  MCP -->|Approved job requests| Function
  MCP <--> Store[(Shared application records)]
  UI[Chainlit and Teams] --> Agent[LangGraph]
  Agent <-->|Streamable HTTP, approvals and feedback| MCP
  Agent -->|Review and evaluation| Curator
  Pipe -->|Managed identity schedules| Curator
  Curator -->|Governed records and refresh| MCP
  Curator -->|Approved publication or rollback| Function
  Curator -->|Sealed evaluation| Agent
```

Arrows into shared records represent access through the backend API. Workspace ID and versioned asset ID travel on catalog events. Question, source run, actor, approval, job, and correlation IDs link the resulting audit records. Asset IDs may be Azure resource-derived, while operation IDs are stable UUIDs. Correlation IDs in a golden run point to individual chat calls and the run has its own parent correlation.

## Platform decisions

| Proposal sketch | Implementation |
| --- | --- |
| Regenerate FastMCP functions on refresh | The MCP Python SDK server builds tool descriptors from the current authorized catalog revision. Streamable HTTP sessions receive invalidation and the chat service performs fresh discovery. Backend REST serves operations that need CAS or operational HTTP status. |
| Spark write or arbitrary view definition | The publisher accepts a structured aggregate over a reviewed source. SQL is constructed by the owning Azure service. This limits name, column, and aggregate choices and supports dry-run and revision recovery. |
| Materialized view for recurring slow aggregation | Serverless SQL accepts an ordinary governed aggregate view. Durable pre-aggregation and Synapse dedicated materialization require engine-specific design and capacity verification. |
| Schema-limited `db_datareader` | The deployment grants access to reviewed views and scoped database identities. Delegated user SQL uses Entra OBO where configured. Fixture mode simulates row scope to validate policy routing. |
| EXPLAIN and RLS on every engine | Engine-specific admission and database-level grants are required. Serverless does not share dedicated SQL’s physical planning and security capabilities. The demo uses filtered views and least-privilege object grants. |
| Telemetry in the dedicated analytics pool | A transactional backend store provides compare-and-swap and append-only revisions. Local uses SQLite. Azure backend expects Postgres. |
| Onboarding notifications from Azure ML Event Grid | The training pipeline publishes an authenticated registration when its immutable storage manifest and MLflow package are ready. Mirroring a version into an authorized Azure ML workspace is a separate operator action. |
| LightGBM in the prototype | The synthetic model uses a scikit-learn classifier. The serving implementation loads a bounded JSON representation with a typed feature signature. |
| Automatic deployment after diagnosis | A reviewer decision starts validation plus baseline evaluation. Structured changes use the Azure publisher and metadata changes use the backend store. A lower candidate score triggers rollback and re-evaluation. |
| Fabric, Purview, Teams, Power BI and industry marketplace | Connectors and portable artifacts are integration surfaces. Endpoint access, tenant/app approvals and partner submission are deployment work. The bundled packs stage proposals through the same reviewer workflow. |

See [coverage](coverage.md) for verification status.
