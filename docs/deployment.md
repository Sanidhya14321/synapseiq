# Azure deployment and verification

## Prerequisites

Use an authorized Azure resource group, subscription quota for the selected region and SKUs, Entra application registrations and scopes, OIDC for release, and a private-network runner for private endpoints. Confirm the Synapse Spark runtime, storage access, Event Grid delivery, Key Vault permissions, Container Apps ingress, Postgres, OpenAI chat and embedding deployments, and a delegated evaluation user in the synthetic workspace.

Azure resource changes start with an approved subscription, resource group and reviewed ARM JSON parameter file. Run the local preflight first. Add `--azure` only after the target subscription and resource group have been authorized for the read-only checks. The preflight reports prerequisite failures without printing credential values.

```sh
make setup
bash automation/deploy.sh compile
PY_AZ=.venv/azure/bin/python
export AZURE_SUBSCRIPTION_ID=your-authorized-subscription-id
export AZURE_RESOURCE_GROUP=your-authorized-sandbox
export SYNAPSEIQ_ARM_PARAMETERS=/path/outside/repo/azure-parameters.json
"$PY_AZ" -m infra.preflight --parameters "$SYNAPSEIQ_ARM_PARAMETERS"
"$PY_AZ" -m infra.preflight --parameters "$SYNAPSEIQ_ARM_PARAMETERS" \
  --azure --subscription "$AZURE_SUBSCRIPTION_ID" --group "$AZURE_RESOURCE_GROUP"
test "$(az account show --query id -o tsv)" = "$AZURE_SUBSCRIPTION_ID"
bash automation/deploy.sh what-if
SYNAPSEIQ_APPLY_RESOURCE_GROUP="$AZURE_RESOURCE_GROUP" bash automation/deploy.sh apply
```

The release workflow publishes revision-tagged images to an authorized ACR after an explicit dispatch. Configure the repository's `azure-release` environment and federated identity for registry publishing. After foundation deployment, configure the identities, Key Vault references, PostgreSQL and released images. Run the same preflight with `--require-apps` before reviewing and applying the app-enabled ARM parameters. The launcher writes ARM outputs to `.synapseiq/azure-outputs.json`.

Use the [Azure-owned runbook](../infra/README.md) for Entra roles and audiences, private routing, Postgres and runtime configuration. For private deployment, register the self-hosted integration runtime, connect it to the VNet, run the network step, and approve both Synapse lake private endpoints before Spark. Run commands from the repository root using package invocation.

```sh
OUTPUTS=.synapseiq/azure-outputs.json
test "$(az account show --query id -o tsv)" = "$AZURE_SUBSCRIPTION_ID"
"$PY_AZ" -m infra.preflight --parameters "$SYNAPSEIQ_ARM_PARAMETERS" --outputs "$OUTPUTS" --require-apps
"$PY_AZ" -m infra.deploy network --outputs "$OUTPUTS" --group "$AZURE_RESOURCE_GROUP"
"$PY_AZ" -m infra.deploy seed --outputs "$OUTPUTS"
"$PY_AZ" -m infra.deploy sql --outputs "$OUTPUTS" --north "$NORTH_ENTRA_PRINCIPAL" --south "$SOUTH_ENTRA_PRINCIPAL"
"$PY_AZ" -m infra.deploy rbac --outputs "$OUTPUTS"
"$PY_AZ" -m infra.deploy function --outputs "$OUTPUTS" --group "$AZURE_RESOURCE_GROUP"
"$PY_AZ" -m infra.deploy artifacts --outputs "$OUTPUTS" --curator-url "$CURATOR_URL" --curator-audience "$CURATOR_AUDIENCE"
```

Deploy the Event Grid template with `sinkEnabled=false` first. After role propagation and the Function queue listener check, deploy it with `sinkEnabled=true`. Verify Entra, DNS, and the endpoints before explicitly starting the three Synapse triggers. A scheduled pipeline confirms submission. The Curator operation record shows evaluation and delivery outcomes.

## Runtime settings

| Component | Configuration |
| --- | --- |
| MCP | `SYNAPSEIQ_PROFILE=azure`, `SYNAPSEIQ_WORKSPACES_FILE`, `SYNAPSEIQ_GRANTS_JSON`, `SYNAPSEIQ_DATABASE_URL` with a Postgres URI, `SYNAPSEIQ_ENTRA_TENANT`, `SYNAPSEIQ_ENTRA_AUDIENCE`, `SYNAPSEIQ_OBO_CLIENT_ID`, `SYNAPSEIQ_OBO_CLIENT_SECRET`, and the workspace-reviewed Synapse/Fabric/Purview mappings. |
| Chat | `SYNAPSEIQ_MODE=live`, `SYNAPSEIQ_UI_AUTH=entra`, `SYNAPSEIQ_BACKEND_URL`, `SYNAPSEIQ_CURATOR_URL`, `CHAINLIT_AUTH_SECRET`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`, `OAUTH_AZURE_AD_*`. Bind the checkpoint path and one active replica unless a distributed checkpoint implementation is configured. |
| Curator | `SYNAPSEIQ_PROFILE=azure`, `BACKEND_URL`, `CHAT_URL`, `CURATOR_URL`, `SYNAPSE_FUNCTION_URL`, `BACKEND_AUDIENCE`, `SYNAPSE_AUDIENCE`, `CURATOR_ENTRA_TENANT`, `CURATOR_AUDIENCE`, `CURATOR_AUTOMATION_OIDS`, `CURATOR_AUTOMATION_WORKSPACES`, `CURATOR_OPENAI_ENDPOINT`, `CURATOR_EMBEDDINGS_DEPLOYMENT`, optional `CURATOR_CHAT_DEPLOYMENT`, `EVAL_TOKEN_FILE`, `EVAL_SUITE_PATH`, `AUTOMATION_RULES_FILE`. For typed anomaly reads, configure the separately authorized Synapse SQL workload identity or `AUTOMATION_READER_TOKEN_FILE`. For the managed deployment, mount the refreshed delegated token read-only through `curatorEvaluatorStorageName`, or configure an equivalent secure file mount. Bind its path with `EVAL_TOKEN_FILE` where required by user OBO. |
| Scheduler | Grant only approved Synapse managed identities access to the corresponding workspace in the Curator allowlist. Nightly, digest and anomaly requests carry a stable source run ID. |
| Optional channels | Teams app registration, SSO and consent. Power BI Desktop for opening the packaged report. A configured Fabric test warehouse, Purview catalog and ServiceNow approval table for their integration smoke tests. |

## Operator checks

Use `make live-check` once the app endpoints, the exact synthetic workspace ID and delegated user credential are configured. For the full path, copy [the exercise manifest](../tests/e2e/live-exercise.example.json) and set actual pipeline/tool names for the installed artifacts.

```sh
.venv/azure/bin/python -m synapse.retail .synapseiq/azure-seed
export EVAL_SUITE_PATH="$PWD/eval/azure_golden_set.json"
export SYNAPSEIQ_PROFILE=azure
export LIVE_WORKSPACE_ID=/subscriptions/.../workspaces/your-synthetic-workspace
export LIVE_ALLOW_SYNTHETIC_MUTATIONS="$LIVE_WORKSPACE_ID"
.venv/curator/bin/python -m tests.e2e.live_verify --exercise /path/to/reviewed-exercise.json --policy --output .synapseiq/live-evidence.json
```

The full exercise additionally requires `LIVE_SYNAPSE_NAME`, `LIVE_LAKE_ACCOUNT`, `LIVE_OTHER_WORKSPACE_ID`, `LIVE_OTHER_WORKSPACE_TOKEN_FILE`, `LIVE_OPERATOR_TOKEN_FILE` and `LIVE_REVIEWER_TOKEN_FILE`. Use workspace-scoped identities with valid token lifetimes. The synthetic test uploads and removes a probe blob. The published raw view reads a retained snapshot. The test may also submit approved Synapse jobs, write a synthetic review, and publish and roll back a Curator view. The recorded evidence distinguishes the completed steps, stable IDs, and elapsed time.

Portal and tenant verification calls remain pending without a configured authorized workspace. Verify Teams in an approved test tenant, open the downloaded project in Power BI Desktop, and compare the Fabric/Purview results to the warehouse and catalog readbacks. Validate data residency, identity grants, private ingress, Event Grid delivery and regional costs with the actual deployment before pilot.

## Remaining verification

| Surface | Concrete prerequisite and verification |
| --- | --- |
| Azure | An approved subscription and resource group, reviewed ARM JSON, provider registrations and deployment and role-assignment permissions. Supply `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` and `SYNAPSEIQ_ARM_PARAMETERS` for scoped preflight. Live verification additionally needs the deployed HTTPS endpoints, an in-network runner with private DNS and integration runtime access, the synthetic workspace ID, and the delegated evaluator, reviewer and operator token files. Run `make live-check` and then the [integrated exercise](#operator-checks). |
| Azure low-level checks | Use separate South and North Azure CLI configuration directories for direct SQL policy probes (`SYNAPSEIQ_SQL_SOUTH_AZ_CONFIG` and `SYNAPSEIQ_SQL_NORTH_AZ_CONFIG`). The Function caller and analyst probes require `SYNAPSEIQ_CATALOG_TOKEN_FILE` and `SYNAPSEIQ_ANALYST_TOKEN_FILE`. Keep the active Azure CLI operator scoped to the sandbox for Synapse and lake actions. Follow the [Azure smoke commands](../infra/README.md). |
| Fabric and Purview | A tenant-authorized Fabric warehouse and SQL identity, plus an authorized Purview account, registered source assets and a reviewed lineage manifest. Verify the endpoint and compare warehouse and catalog readbacks using the [Azure roadmap checks](../infra/README.md#roadmap-validation). |
| Teams | A staging Bot Service registration, HTTPS callback, approved OAuth connection and staging Teams tenant. Install privately and run the delegated query and approval smoke in the [channel contract](../integrations/CONTRACT.md#microsoft-teams). |
| Power BI | A Windows Power BI Desktop session for opening and refreshing the PBIP. Hosted publication additionally requires an approved source template, governed semantic model, two approved workspaces and the Entra delivery identity. Run the export, open/refresh and idempotent publication checks in the [channel contract](../integrations/CONTRACT.md#power-bi). |
| ServiceNow | An approved instance and read-scoped approval table credential, paired with delegated reviewer and requester tokens. Run the wrong-actor, assigned-actor and replay checks in the [channel contract](../integrations/CONTRACT.md#servicenow). |
| Docker Compose | The current host lacks Docker. On a machine with a reachable Docker Engine and Compose v2, check `docker info --format '{{.ServerVersion}}'` and `docker compose version`. Export a fixture session signing secret for the shell with `export CHAINLIT_AUTH_SECRET="$(openssl rand -hex 32)"`. Run `docker compose config --quiet`, then `docker compose build` and verify the health endpoints after `docker compose up`. |
| GitHub Actions | This working directory lacks Git metadata and an authorized GitHub repository. Hosted CI needs an approved `OWNER/REPO` and a checked-in revision containing `.github/workflows/`. Release also needs the `azure-release` environment, Entra OIDC federation, `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, and an approved ACR with push rights. Verify the workflow in that repository before an authorized dispatch of `gh workflow run release.yml --repo OWNER/REPO -f acr=AUTHORIZED_ACR`. |
