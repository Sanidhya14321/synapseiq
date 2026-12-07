# Deployment

SynapseIQ is three containers (backend, Curator, chat/web), a PostgreSQL warehouse the backend reads with a read-only role, and an application store (Postgres recommended). No cloud-specific services are required.

## 1. Warehouse

1. Create a read-only role and grant it `USAGE` on your analytics schemas and `SELECT` on their tables (`automation/real_data.py` `load_postgres` shows the grants).
2. Describe datasets in a catalog metadata file (`SYNAPSEIQ_FIXTURE_CATALOG`; rows optional): descriptions, reviewed view definitions and models.
3. Describe governance in the workspace manifest (`SYNAPSEIQ_WORKSPACES_FILE`): PII columns, row-scope columns, `max_scan_rows`, protected views. Size `max_scan_rows` to your tables.

## 2. Services

```sh
REGISTRY=ghcr.io/<owner> REVISION=$(git rev-parse HEAD) automation/release.sh   # build and push images
```

| Service | Key settings |
| --- | --- |
| backend | `SYNAPSEIQ_WAREHOUSE_URL=postgresql://reader@host/db`, `SYNAPSEIQ_DATABASE_URL=postgresql+psycopg://…` (store), `SYNAPSEIQ_WORKSPACES_FILE`, `SYNAPSEIQ_FIXTURE_CATALOG`, identity settings below |
| chat/web | `SYNAPSEIQ_BACKEND_URL`, `SYNAPSEIQ_CURATOR_URL`, planner (`SYNAPSEIQ_PLANNER`, `SYNAPSEIQ_LLM_*` or `AZURE_OPENAI_*`) |
| curator | `BACKEND_URL`, `CHAT_URL`, service tokens |

`docker compose up --build` (or `make container-up` with Apple container) runs the same three services locally.

## 3. Identity

- **Local and demo:** `SYNAPSEIQ_PROFILE=fixture`, with fixture users and tokens from `automation/fixtures/backend.env`.
- **Production:** `SYNAPSEIQ_PROFILE=azure` selects Microsoft Entra ID bearer validation (`SYNAPSEIQ_ENTRA_TENANT`, audience) and requires `SYNAPSEIQ_WAREHOUSE_URL`. The profile name is historical: it controls identity only, and no Azure data services are used. Grants map identities to workspace roles and row scopes (`SYNAPSEIQ_GRANTS_JSON`).

## 4. Checks after deploy

```sh
make real-data-check REAL=<catalog dir> REAL_PORT_BASE=<port>   # answers vs ground truth, row scope, PII, approvals, Synapse transport
automation/build_synapse_connector.sh --check                    # generated Synapse server matches the CLI
```

Review `request failed ... code=` lines in the backend, Curator and chat logs first when debugging 4xx responses.
