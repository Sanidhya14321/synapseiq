# Tool names: plain Auto vs `--smart-names`

Recorded by `automation/smart_names.sh` (Synapse CLI 0.1.9).

| Auto name | Auto description | Smart name | Smart description |
|---|---|---|---|
| `workspaces` | List the SynapseIQ workspaces this caller can use, with the caller's roles in each. | `list_workspaces` | List the SynapseIQ workspaces the authenticated caller has access to, along with their roles and workspace configuration labels. |
| `discover` | List the governed SynapseIQ tools (datasets, views and ML models) this caller may use in a workspace. | `list_workspace_tools` | List governed SynapseIQ tools including datasets, views, and ML models available to the caller within a specific workspace. |
| `my_access` | Explain what this caller may see in a workspace: roles, row scope, withheld personal columns, row and cost limits, and which actions wait for approval. | `get_workspace_access` | Retrieve caller permissions, row scopes, withheld PII columns, resource limits, and approval policies for a given workspace. |
| `call` | Run one governed SynapseIQ tool under the caller's role, row-scope, PII and approval policy. | `execute_workspace_tool` | Execute a specific governed SynapseIQ tool within a workspace, respecting the caller's role, row-scope, PII, and approval policies. |
| `list_approvals` | List recent approval requests for paused governed jobs that this caller may see. | `list_workspace_approvals` | List recent approval requests for paused governed jobs within a workspace that the caller is authorized to view. |
| `get_approval` | Read one approval request: pending, approved or declined. Once approved, repeat the paused call with this approval_id. | `get_workspace_approval` | Retrieve the status (pending, approved, or declined) of a specific approval request within a workspace. |
| `glossary` | Read reviewed business definitions and reviewer-verified example questions with SQL for tables this caller may read. | `get_workspace_glossary` | Read reviewed business definitions, glossary entries, and verified example questions with SQL for accessible tables in a workspace. |
