# Deploy and verify SynapseIQ on Azure

## Prerequisites

Use an authorized resource group in an enabled subscription with quota for
Synapse Spark, the chosen Foundry model deployments, Flex Consumption, and
PostgreSQL Flexible Server. Pick a region supporting the intended resource
and network SKUs. Supply a currently available chat model, version and SKU
explicitly. For a residency requirement, choose a permitted deployment type
and geography. [Foundry model availability](https://learn.microsoft.com/azure/ai-services/openai/concepts/models)

Install Azure CLI, Bicep and Python 3.12. Start on a runner with private DNS
and VNet access for data-plane actions. The Azure CLI identity needs
deployment and role-assignment authority where appropriate, plus Synapse
artifact permissions, database Entra administration and scoped Blob Data
Contributor access to the retail, published and landing containers. The assigned
workspace/Spark identities perform normal runtime work.

Provision two separate Entra analyst accounts such as a North-only user and
a South-only user. Give each user access to the application API and no
storage account data roles. Supply their unique user principal names to the
SQL bootstrap script. Configure corresponding grants in Agent 2 using the
users' object IDs, role and matching region. To test total counts or run the
live golden suite, grant a separate evaluator `retail_reader` and all four
serverless region roles. Store the evaluator's delegated app access token
and refresh mechanism in an operator-managed secret delivery path as required
by the Curator. The live and fixture seeds differ.

Pre-create the Entra API registrations in the target tenant:

- The execution API registration exposes an Application role such as
  `Execution.Call`. Enable assignment required on its service principal.
  Assign the role to the Synapse workspace identity, catalog managed
  identity, and Curator managed identity. The Function also checks caller
  object IDs per route. Set `notifierAudience` to the Application ID URI
  such as `api://<application-client-id>`.
- Use the catalog API's Entra registration for user and service
  authentication. Configure the delegated API scope used by Agent 3 and
  Azure SQL Database `user_impersonation` for OBO. Grant the catalog
  notifier identity the app role required by Agent 2 and grant that OID
  the notifier role for the exact workspace in `SYNAPSEIQ_GRANTS_JSON`.
  Catalog callers must use a registered API audience.
- Configure the Curator audience and grant the workspace identity the
  Curator run role where its application requires it. Configure the
  Curator's own service identity for its approved backend and Function
  operations. Azure Container Apps selects the assigned identities by
  `AZURE_CLIENT_ID`.

The supplied Graph helper assigns an existing application role after its
resource app and identity exist. Run only as an authorized tenant operator.

```bash
uv run --no-project --python 3.12 --with-requirements infra/requirements.txt \
  python -m infra.entra --resource-app-id "$EXECUTION_APP_ID" \
  --principal-id "$WORKSPACE_PRINCIPAL_ID" --role Execution.Call
```

## Infrastructure and private routing

From the repository root, run `make setup`. Set `AZURE_SUBSCRIPTION_ID`,
`AZURE_RESOURCE_GROUP` and `SYNAPSEIQ_ARM_PARAMETERS` to the explicitly
authorized scope and reviewed ARM JSON parameter file. The environment-backed
`main.example.bicepparam` is a separate example for Bicep CLI use. The
integrated `automation/deploy.sh` wrapper accepts an ARM JSON parameters file
and writes `.synapseiq/azure-outputs.json`.

```bash
PY_AZ=.venv/azure/bin/python
OUTPUTS=.synapseiq/azure-outputs.json
bash automation/deploy.sh compile
"$PY_AZ" -m infra.preflight
"$PY_AZ" -m infra.preflight --azure
test "$(az account show --query id -o tsv)" = "$AZURE_SUBSCRIPTION_ID"
bash automation/deploy.sh what-if
SYNAPSEIQ_APPLY_RESOURCE_GROUP="$AZURE_RESOURCE_GROUP" bash automation/deploy.sh apply
"$PY_AZ" -m infra.preflight --outputs "$OUTPUTS"
```

The first preflight reads local configuration only. `--azure` reads sign-in,
provider registration, resource group visibility, and the caller's listed
ARM deployment permissions in the named scope. Run with `--require-apps`
against the app-enabled ARM parameter file to check image and runtime
settings. The check reports setting names and permission names. It leaves
data-plane role assignments, service quotas, and private endpoint reachability
to Azure validation and explicit smoke checks. [Azure permissions API](https://learn.microsoft.com/rest/api/authorization/permissions/list-for-resource-group?view=rest-authorization-2022-04-01)

The foundation pass may omit the app images. Its required parameter names
are `prefix`, `entraAdminName`, `entraAdminObjectId`, `workspaceSqlPassword`,
`postgresAdminPassword`, `notifierAudience`, `catalogAudience`, `chatModel`,
`chatVersion` and `chatDeploymentSku`. For private routing, set
`selfHostedIrName`. The catalog refresh URL defaults to the managed Container
Apps catalog ingress at `/admin/refresh`. Set `catalogRefreshUrl` only when
using a separately authorized receiver. Keep approved bootstrap secrets in
the deployment environment or resolve them from Key Vault with ARM secret
references. An operator with subscription approval handles any missing
provider registrations before what-if or apply.

The parameterized main deployment enables managed networking by default.
Synapse, the Function ingress, Foundry, Key Vault and PostgreSQL use private
routing. The lake and Event Grid queue remain on Selected Networks with
trusted-service access for Synapse SQL and Event Grid's system identity.
Clients still need data RBAC. The Function listens on the private queue.
This avoids sending Event Grid push requests to a private Function HTTP
endpoint. [Event Grid authenticated delivery](https://learn.microsoft.com/azure/event-grid/deliver-events-using-managed-identity)

Set the self-hosted Integration Runtime name at infrastructure deployment
time to provision the runtime. Register a Windows SHIR node in or routed to the VNet. It must
resolve and reach the Function and Curator on HTTPS. Use the same runtime
name when you publish the Synapse pipelines. Synapse uses a self-hosted
runtime for private Web Activity targets. [Web Activity networking](https://learn.microsoft.com/azure/data-factory/control-flow-web-activity)

```bash
az synapse integration-runtime show --workspace-name "$AZURE_SYNAPSE_WORKSPACE" \
  --resource-group "$AZURE_RESOURCE_GROUP" --name "$SYNAPSEIQ_PRIVATE_IR_NAME" -o table
```

Obtain SHIR registration credentials through the authorized Synapse Studio
workflow and keep them out of shell logs. Create the outbound Synapse
managed private endpoints using the deployment helper, and approve
the exact pending Blob and DFS pair as the lake resource owner. Use
`az network private-endpoint-connection list --id "$LAKE_RESOURCE_ID"`
to get the pending connection IDs and
`az network private-endpoint-connection approve --id "$CONNECTION_ID" --description 'Approved Synapse lake link'`.
Verify `az synapse managed-private-endpoints list --workspace-name "$AZURE_SYNAPSE_WORKSPACE"`.
[Synapse managed endpoints](https://learn.microsoft.com/azure/synapse-analytics/security/synapse-workspace-managed-private-endpoints)

## Data-plane bootstrap

Export `AZURE_SYNAPSE_WORKSPACE`, `LAKE_NAME`, `LAKE_RESOURCE_ID`,
`FUNCTION_STORAGE_NAME`, `AZURE_LOCATION`, `CURATOR_URL`, and `BACKEND_URL`
from `workspaceName`, `lakeAccount`, `lakeResourceId`, `hostStorage`,
`azureLocation`, `curatorUrl`, and `catalogUrl` in `$OUTPUTS`. Set the North and South
analyst UPNs as `NORTH_ENTRA_PRINCIPAL` and `SOUTH_ENTRA_PRINCIPAL`.
`CURATOR_AUDIENCE` is the Entra resource URI used to acquire the Curator
application token. Run the deployment helpers as modules from the root.

1. Register the private integration runtime node. Request the two managed
   private endpoints, then approve and read back the specific pending
   Blob and DFS connections before loading the seed or running Spark.

   ```bash
   "$PY_AZ" -m infra.deploy network --outputs "$OUTPUTS" --group "$AZURE_RESOURCE_GROUP"
   ```

2. Load the immutable synthetic seed, publish the SQL objects and grant the
   workload's Synapse roles.

   ```bash
   "$PY_AZ" -m infra.deploy seed --outputs "$OUTPUTS"
   "$PY_AZ" -m infra.deploy sql --outputs "$OUTPUTS" \
     --north "$NORTH_ENTRA_PRINCIPAL" --south "$SOUTH_ENTRA_PRINCIPAL"
   "$PY_AZ" -m infra.deploy rbac --outputs "$OUTPUTS"
   ```

3. Complete the Entra assignments and initialize the PostgreSQL runtime
   login. Generate the workspace configuration using the command below.
   Configure the app-enabled ARM parameter file with the reviewed images,
   Azure File mounts and runtime settings. Run preflight with
   `--require-apps`, then repeat the reviewed what-if and apply. Deploy the
   Azure Functions ZIP to the Flex Consumption app from the authorized runner.

   ```bash
   "$PY_AZ" -m infra.preflight --require-apps --outputs "$OUTPUTS"
   "$PY_AZ" -m infra.deploy function --outputs "$OUTPUTS" --group "$AZURE_RESOURCE_GROUP"
   ```

4. Publish and read back the Synapse artifacts. Create the Event Grid topic
   and role assignments with `sinkEnabled=false`. Repeat with
   `sinkEnabled=true` once those assignments propagate and the queue listener
   is healthy.

   ```bash
   "$PY_AZ" -m infra.deploy artifacts --outputs "$OUTPUTS" \
     --curator-url "$CURATOR_URL" --curator-audience "$CURATOR_AUDIENCE"
   az deployment group create --name synapseiq-event-grid --resource-group "$AZURE_RESOURCE_GROUP" \
     --template-file infra/event-grid.bicep \
     --parameters lakeAccount="$LAKE_NAME" hostStorage="$FUNCTION_STORAGE_NAME" \
                  location="$AZURE_LOCATION" sinkEnabled=false --output none
   ```

5. Run the live health, data-plane, and identity checks below, then start
   each verified schedule explicitly using
   `az synapse trigger start --workspace-name "$AZURE_SYNAPSE_WORKSPACE" --name "$TRIGGER"`.
   The schedules are `tr_nightly_curator`, `tr_daily_digest` and
   `tr_daily_anomaly`. A schedule reports that the Curator accepted its
   request. Check the Curator operation record for the eventual result.
   Before enabling the anomaly schedule, mount the approved workspace
   rules and set `AUTOMATION_RULES_FILE`. Configure a delegated reader token
   file or the separately scoped backend SQL workload identity.

The jobs identity runs and monitors deployed pipelines. The publication
identity creates reviewed views and checks append targets. The author
identity publishes constrained Synapse schedules. These are distinct
managed identities selected by the Function adapters. The catalog identity
gets only SQL metadata visibility. Serverless uses restricted views and
denies ad-hoc bulk operations to readers. Dedicated SQL uses native RLS
and dynamic data masking. Both features require the `live.py` checks
under the two analysts' signed-in identities. [Synapse SQL feature support](https://learn.microsoft.com/azure/synapse-analytics/sql/overview-features)

Reusable workspace config and cost inputs:

```bash
"$PY_AZ" -m infra.workspaces --outputs "$OUTPUTS" \
  --spark-node-hour-usd "$SPARK_NODE_HOUR_USD" \
  --query-scan-bound-usd "$QUERY_SCAN_BOUND_USD" --budget-usd "$ACTION_BUDGET_USD" \
  > infra/.azure-workspaces.json
```

The operator supplies the regional rates and query bounds. Spark reserves
up to five nodes. Operation estimates multiply the configured rate by
reserved node-hours using the documented job durations. These estimates
exclude cluster startup variability and any tenant-specific taxes or
discounts. Use pipeline run duration, Spark metrics, Azure cost measurements
and currency to report actual results.

## Services and outputs

| Output | Consumer configuration |
| --- | --- |
| `workspaceId`, `workspaceName`, `sqlHost`, `sqlDatabase`, `sparkPool`, `dedicatedPool` | Backend workspace manifest, Synapse data-plane release and access checks. Use the full lowercase workspace ID through service APIs. |
| `notifierUrl`, `executionAudience` | Agent 2 per-workspace `function_url` and `function_audience`, or `SYNAPSEIQ_AZURE_FUNCTION_URL` and `SYNAPSEIQ_AZURE_FUNCTION_AUDIENCE`. Curator uses `SYNAPSE_FUNCTION_URL` and `SYNAPSE_AUDIENCE`. |
| `lakeAccount`, `hostStorage` | Storage and Event Grid provisioning; `landing` holds uploads, `retail` holds seed and immutable snapshots, `work` holds Spark inputs, receipts and staged scores, `state` holds restricted approval operations and delivery records, `published` holds authorized output records, and `artifacts` holds model packages, and `system` is the Synapse workspace filesystem. |
| `postgresHost`, `postgresDatabase` | Agent 2 owns migrations. Through private networking, create a scoped `synapseiq_runtime` database login with only the app database's schema privileges. Store the TLS-validated connection URI as a Key Vault secret and configure `SYNAPSEIQ_DATABASE_URL`. |
| `openAiEndpoint` | `AZURE_OPENAI_ENDPOINT` / `CURATOR_OPENAI_ENDPOINT`. Deployments are `chat` and `embeddings`. |
| `workspacePrincipalId`, `notifierPrincipalId`, `catalogClientId`, `identities` | App-role assignments, caller OID grants and explicit managed identity selection. |

Supply catalog, agent and Curator images only after images are present in an
authorized registry. For ACR, grant each application identity `AcrPull` on the registry
before the image-enabled deployment and pass `containerRegistryServer`. Set Agent 2's
`SYNAPSEIQ_PROFILE=azure`, workspace manifest or JSON, backend API audience (the exact `aud` claim),
tenant and OBO client ID/credential. Set Curator and UI variables from
their contracts. To wire Key Vault references in the ARM deployment, use
`catalogDatabaseSecretUri` or the matching app's `*KeyVaultSecrets` entries
`{name,keyVaultUrl}` and `*RuntimeSettings` entries
`{name,secretRef}`. Keep plain secret values out of ARM parameter files.
For agent checkpoints, configure pre-registered Container Apps environment
storage with `agentCheckpointStorageName`. The agent runs a single replica.
Exercise SQLite file locking with that share before treating it as durable.
An empty storage setting uses the container's temporary filesystem.
For the Curator, pre-register a read-only Container Apps environment
storage share and use `curatorEvaluatorStorageName`. The deployment reads a
securely refreshed delegated token file named `token` from that mount.
The curated Azure golden suite is bundled at `/app/eval/azure_golden_set.json`.
Verify the token file permissions and refresher on the authorized runner.
For the catalog, supply generated workspace configuration in
`SYNAPSEIQ_WORKSPACES_JSON` or point `SYNAPSEIQ_WORKSPACES_FILE` at a file
readable inside its container.

## Live checks and operational recovery

From the private runner, verify DNS and TLS on the deployed endpoints
before exercising the services. Obtain `FUNCTION_URL` and `CHAT_URL` from
`notifierUrl` and `chatUrl` in the deployment outputs.

```bash
curl --fail --silent --show-error "$BACKEND_URL/ready"
curl --fail --silent --show-error "$FUNCTION_URL/api/health"
curl --fail --silent --show-error "$CURATOR_URL/health"
curl --fail --silent --show-error "$CHAT_URL/health"
```

Use a disposable authorized workspace for the mutation checks. Both
commands read `--outputs` from the approved ARM deployment and select the
subscription from its workspace ID. The modes have separate identity
requirements.

| Command mode | Required identities and inputs |
| --- | --- |
| `--verify-read-policies` | Two signed-in Azure CLI profile directories in `SYNAPSEIQ_SQL_SOUTH_AZ_CONFIG` and `SYNAPSEIQ_SQL_NORTH_AZ_CONFIG`. Use the actual users granted in SQL bootstrap. This obtains Azure SQL tokens and checks row scopes, masking, fact grains and distinct counts in each provisioned pool. |
| `--exercise-synthetic-workflows` | `--backend-url` with the approved catalog HTTPS URL. The active Azure CLI operator needs Synapse pipeline execution/readback and Blob Data Contributor on the synthetic landing container. `SYNAPSEIQ_CATALOG_TOKEN_FILE` holds a fresh Function-audience app bearer from the catalog managed identity or a separately allow-listed test caller. `SYNAPSEIQ_ANALYST_TOKEN_FILE` holds a fresh delegated catalog API bearer allowed to discover the synthetic datasets and models. |

The direct SQL checks exercise database policies with the selected analysts.
For the governed API, use the [integrated verification guide](../docs/deployment.md)
with its delegated evaluator, operator and reviewer contexts. The direct
workflow smoke calls the Function with the service identity to isolate
the Azure execution boundary.

```bash
PYTHONPATH=. "$PY_AZ" tests/azure/live.py --outputs "$OUTPUTS" --verify-read-policies
PYTHONPATH=. "$PY_AZ" tests/azure/live.py --outputs "$OUTPUTS" \
  --exercise-synthetic-workflows --backend-url "$BACKEND_URL"
```

The synthetic-workflow command removes and republishes the incremental
view, uploads a unique Parquet, verifies tool discovery, trains and
registers a model, predicts, checks drift, scores, rescores, and retrains.
It prints elapsed time for observed stages. End-to-end freshness and
answer latency beyond Azure are measured by Agent 4's integrated checks.

To verify Curator deployment, use its normal approval flow in the same
disposable workspace to publish and roll back the shape in
`synapse/fixtures/publication.json`. The Function returns the exact event
and version on every replay. For a rejected outbox item, read its record
under `state/outbox/<event_id>`, fix the endpoint or Entra grant, and reset
only the status to `pending` under a blob lease. The replay uses the
original request bytes. For an ambiguous Synapse launch, compare the
request's stable job ID with Synapse pipeline run parameters before
approving a new job ID. Raw file content errors are visible in
`landing-events-poison`; Event Grid delivery failures land in the
`deadletter` container. A failed or cancelled job keeps a terminal receipt.

## Roadmap validation

- **Purview.** In a tenant-authorized Purview Data Map, register/scan the
  Synapse and ADLS sources. Create the manifest from real scanned asset
  GUIDs using `synapse/fixtures/purview.json` as the shape. Run
  `"$PY_AZ" -m infra.roadmap purview --account "$PURVIEW_ACCOUNT" --manifest "$PURVIEW_LINEAGE_MANIFEST"`.
  It upserts a stable Process qualified name and reads back lineage and
  classifications. The caller needs collection Data Curator permissions.
  [Purview custom lineage](https://learn.microsoft.com/purview/data-gov-api-create-lineage-relationships)
- **Fabric.** Grant the intended Entra user and catalog principal item
  access and test tenant policy for service principals. Run
  `"$PY_AZ" -m infra.roadmap fabric --endpoint "$FABRIC_SQL_ENDPOINT" --database "$FABRIC_DATABASE"`.
  Add the printed SQL target under its own workspace manifest entry with
  its own grants and classification policy. This verifies TDS reachability
  with the signed-in identity and lists only catalog metadata.
  [Fabric warehouse connectivity](https://learn.microsoft.com/fabric/data-warehouse/connectivity)
- **Federation.** Deploy/discover each authorized Synapse workspace
  independently and merge the generated maps keyed by their full resource
  IDs. Keep one SQL target per entry to prevent table name collisions.
  Test each workspace using its separately scoped user grant and
  `X-Workspace-ID`. Workspace scope stays in the catalog, approval and
  execution boundary. SQL queries remain within one endpoint.
- **Authentication and audit.** Use Agent 2's normal approval-driven
  `write_back` and pipeline-authoring tools. For write-back, read the
  order review through `curated.order_reviews` and assert correlation and
  approval IDs in the audit record. For authoring, validate, publish a
  disabled trigger, then explicitly authorize enable. Check it with
  `az synapse trigger show --workspace-name "$AZURE_SYNAPSE_WORKSPACE" --name "$APPROVED_TRIGGER"`.
- **Azure ML registry mirror.** The built-in registry uses immutable Azure
  Storage manifests and MLflow packages. To mirror an existing version
  into an authorized Azure ML workspace, use the command in
  [the ML runbook](../ml/README.md). The Function remains the bounded live
  inference endpoint.

The local checks compile ARM templates and use synthetic fixtures or test doubles. Azure service verification is pending.
