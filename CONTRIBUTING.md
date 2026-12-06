# Contributing to SynapseIQ

Thanks for helping. This guide covers the local loop, the checks a change must pass, and the project conventions.

## Set up

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Make, and Node 20+ with Playwright for the browser smoke test.

```sh
make setup   # four venvs under .venv/: backend, curator, chat, azure
make dev     # fixture stack: backend :8000, curator :8001, web :8002
```

On macOS you can use `make container-up` (Apple `container`) instead. If 8000–8002 are taken, use `PORT_BASE=8100 make container-up` and export the URLs it prints. You need no cloud accounts or secrets for local work. See [docs/configuration.md](docs/configuration.md).

## Before opening a pull request

With a fresh fixture stack running:

```sh
make test        # unit suites (each runs in its own venv)
make test-e2e    # HTTP/MCP integration against the running stack
make test-web    # CSV unit test + Playwright browser smoke
make evaluate    # golden set + red-team policy suite; accuracy must not drop
```

CI runs `make fixture-acceptance` on every push. Keep it green.

## Conventions

- **Contracts first.** Interface changes start in `agent/CONTRACT.md`, `backend/CONTRACT.md`, `curator/CONTRACT.md` or `synapse/CONTRACT.md`. Update the contract in the same PR.
- **Governance is not optional.** New data paths go through the MCP policy layer (`mcp_server/`), honour row scoping, and never return PII columns to callers who lack the grant. New SQL paths must pass the sqlglot guard in `mcp_server/query.py`.
- **Curator changes are reviewed and evaluated.** Anything that alters what the agent knows (glossary, views, verified queries) is a proposal that a reviewer approves, the evaluator scores, and the curator rolls back automatically on regression.
- **Tests with behaviour.** Add a regression test for every fix. Put fixture-only behaviour behind the fixture profile and say so in the docs.
- **Docs.** User-visible changes update `README.md`, `ui/README.md` or `docs/operations.md`, and `CHANGELOG.md` under *Unreleased*.
- **Secrets.** Never commit `.env` files, tokens or Azure parameter files. Keep `azure-parameters.json` outside the repository.

## Commits and reviews

Keep commits focused and write them in the imperative mood ("Add CSV export"). Small PRs with a clear test plan get reviewed fastest. Use the PR template.

## Reporting security issues

Don't open public issues for vulnerabilities. See [SECURITY.md](SECURITY.md).

By contributing you agree that your contributions are licensed under the [MIT License](LICENSE) and that you will follow the [Code of Conduct](CODE_OF_CONDUCT.md).
