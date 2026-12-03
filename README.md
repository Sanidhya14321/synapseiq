# SynapseIQ

SynapseIQ turns the datasets and registered ML models in an Azure Synapse workspace into discoverable MCP tools. LangGraph routes analyst questions to governed reads and pauses jobs for human approval. Chainlit presents answers with sources and SQL. The Curator proposes changes from opted-in failures, asks a reviewer to approve publication, evaluates the result, and rolls back a candidate when accuracy drops.

## Run the local fixture stack

Requirements are Python 3.12, [uv](https://docs.astral.sh/uv/), and Make. Use separate environments for the four Python services.

```sh
make setup
make dev
```

Open the [SynapseIQ workspace](http://127.0.0.1:8002/). Sign in as `reviewer` to access Curator, approvals, and operations. The fixture also has `analyst`, `south`, `operator`, and `federated` roles. The default fixture password is `local-demo`. Backend, Curator, and the web application listen on loopback ports 8000, 8001, and 8002. `.synapseiq/` holds local logs and state. The original [Chainlit interface](http://127.0.0.1:8002/chat/) is available on the same service.

From another terminal, run the service tests, integration tests against the running stack, and evaluation:

```sh
make test
make test-e2e
make evaluate
```

For the full acceptance run, including the metadata and vocabulary exercises, use isolated state, loopback ports and durable benchmark receipts. For example, use `make fixture-acceptance STATE=.synapseiq/acceptance-run`. The runner refuses an existing evidence path before running checks. Choose a new path for each run, including retries after a failure. Set `PORT_BASE` to select three different consecutive ports.

On macOS with [Apple container](https://github.com/apple/container) (no Compose needed), run `make container-up` to build and start the same three services on the same ports; `make container-down` stops them. Docker users can supply a local session signing secret and start the same three services with `docker compose up --build`. Fixture mode uses synthetic SQLite data and scoring/job adapters. It exercises the app services over HTTP and MCP with a deterministic planner.

## Codebase and documentation

- Find the service entry points, contracts, fixtures, and tests in the [codebase map](docs/README.md).
- Use the [web workspace guide](ui/README.md#web-workspace) to find each feature and run the browser smoke test.
- For Azure setup and ongoing operation, see the [deployment guide](docs/deployment.md) and [operations guide](docs/operations.md).
- For review and presentation, use the [fixture results](eval/results/README.md) and [demo runbook](docs/demo/runbook.md).
