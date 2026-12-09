.PHONY: app test-product setup check dev connect test-mcp-client container-up container-down test test-curator test-e2e test-metadata-e2e test-web evaluate fixture-acceptance judge-proof real-data real-data-postgres real-data-dev real-data-check real-world real-world-demo

setup:
	uv venv --allow-existing --python 3.12 .venv/backend
	uv pip install --python .venv/backend/bin/python -r backend/requirements.txt pytest
	uv venv --allow-existing --python 3.12 .venv/curator
	uv pip install --python .venv/curator/bin/python -r curator/requirements.txt pytest
	uv venv --allow-existing --python 3.12 .venv/chat
	uv pip install --python .venv/chat/bin/python -r tests/experience/requirements.txt -r integrations/requirements.txt

check:
	.venv/curator/bin/python -m automation.check fixture

dev: check
	.venv/curator/bin/python -m automation.dev

test-curator:
	.venv/curator/bin/python -m pytest -q tests/curator

test: test-curator
	.venv/backend/bin/python -m pytest -q tests/backend tests/e2e/test_connect_database.py
	.venv/chat/bin/python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/experience

# SynapseIQ as a product: sign up, explore the shared sample, connect your own database from the browser.
# State (accounts, connected databases, encrypted URLs) persists in .synapseiq/app.
app:
	SYNAPSEIQ_UI_AUTH=local SYNAPSEIQ_ACCOUNTS=1 SYNAPSEIQ_DOTENV=1 \
	SYNAPSEIQ_DERIVED_URL=$(or $(SYNAPSEIQ_DERIVED_URL),postgresql://synapseiq@127.0.0.1:55432/synapseiq_derived) \
	SYNAPSEIQ_SIGNUP_WORKSPACES='{"retail":{"roles":["reader","sql","analyst"],"owner":false}}' \
	.venv/curator/bin/python -m automation.dev --state $(or $(STATE),.synapseiq/app) --port-base $(or $(PORT_BASE),8000)

# Browser journey against `make app`: sign up, connect a database from the web, ask, invite (needs PostgreSQL).
test-product:
	SYNAPSEIQ_TEST_WAREHOUSE=$(or $(SYNAPSEIQ_TEST_WAREHOUSE),postgresql://synapseiq@127.0.0.1:55432/postgres) \
	.venv/backend/bin/python -m pytest -q tests/e2e/test_product_journey.py

connect:  # make connect URL=postgresql://reader@host:5432/db [WORKSPACE=name] [SCHEMAS=public] [PORT_BASE=8260]
	@test -n "$(URL)" || (echo "usage: make connect URL=postgresql://user@host:5432/database" && exit 2)
	.venv/backend/bin/python -m automation.connect "$(URL)" $(if $(WORKSPACE),--workspace $(WORKSPACE)) $(if $(SCHEMAS),--schemas $(SCHEMAS)) $(if $(SIGNUP),--signup $(filter-out all,$(SIGNUP))) --port-base $(or $(PORT_BASE),8260)

test-mcp-client:  # with `make dev` running: a real MCP client drives the Synapse-generated server with a personal token
	SYNAPSEIQ_RUN_MCP_CLIENT=1 .venv/chat/bin/python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/e2e/test_mcp_client.py

test-e2e:
	.venv/curator/bin/python -m pytest -q tests/e2e/test_fixture_stack.py -k 'not test_semantic_pack_metadata_and_rejection'
	SYNAPSEIQ_RUN_EXPERIENCE_HTTP=1 .venv/chat/bin/python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/experience/test_live_fixture.py

test-metadata-e2e:
	.venv/curator/bin/python -m pytest -q tests/e2e/test_fixture_stack.py -k test_semantic_pack_metadata_and_rejection

test-web:
	node --test tests/experience/narrate.test.mjs tests/experience/csv_export.test.mjs tests/experience/answer_change.test.mjs
	node tests/experience/web_smoke.cjs

evaluate:
	LOCAL_EVAL_TOKEN=$${LOCAL_EVAL_TOKEN:-dev-evaluator-compare} .venv/curator/bin/python -m eval.run_eval --policy --approval-fixtures

fixture-acceptance:
	bash automation/fixture_acceptance.sh "$${STATE:?Set STATE to a new evidence directory}" "$${PORT_BASE:-8120}"

judge-proof:
	bash automation/judge_proof.sh "$${STATE:?Set STATE to a new evidence directory}" "$${PORT_BASE:-8150}"

container-up:
	bash automation/container.sh up

container-down:
	bash automation/container.sh down

# Real public retail records (UCI Online Retail II, CC BY 4.0) on the local stack: no Azure needed.
REAL ?= .synapseiq/real
REAL_PORT_BASE ?= 8230
real-data:
	uv run -q --no-project --with openpyxl --with httpx python -m automation.real_data $(REAL)/catalog.json

PG_PORT ?= 55432
PG_URL ?= postgresql://synapseiq@127.0.0.1:$(PG_PORT)/retail
WAREHOUSE ?= postgres
real-data-postgres:
	@test -f $(REAL)/catalog.json || $(MAKE) real-data
	automation/postgres.sh $(REAL)/../pg $(PG_PORT)
	.venv/backend/bin/python -m automation.real_data $(REAL)/source/retail_2011.csv $(REAL)/catalog.json --postgres $(PG_URL)

# WAREHOUSE=postgres (default): queries run on PostgreSQL as the read-only role. WAREHOUSE=memory: in-memory tables.
real-data-dev: check
	@test -f $(REAL)/catalog.json || $(MAKE) real-data
	@if [ "$(WAREHOUSE)" = postgres ]; then $(MAKE) real-data-postgres; fi
	$(if $(filter postgres,$(WAREHOUSE)),SYNAPSEIQ_WAREHOUSE_URL=$(subst //synapseiq@,//synapseiq_reader@,$(PG_URL)) SYNAPSEIQ_FIXTURE_CATALOG=$(abspath $(REAL))/catalog-meta.json,SYNAPSEIQ_FIXTURE_CATALOG=$(abspath $(REAL))/catalog.json) \
	SYNAPSEIQ_WORKSPACES_FILE=$(abspath $(REAL))/workspaces.json \
	SYNAPSEIQ_SPONSOR_TRACE=1 .venv/curator/bin/python -m automation.dev --state $(REAL)/state --port-base $(REAL_PORT_BASE)

real-data-check:
	.venv/chat/bin/python -m automation.real_data_check --catalog $(REAL)/catalog.json \
	  --backend http://127.0.0.1:$(REAL_PORT_BASE) --chat http://127.0.0.1:$$(($(REAL_PORT_BASE)+2)) \
	  --log $(REAL)/state/chat.log --report $(REAL)/report.json

real-world:  ## load the Chinook music store (pinned, checksummed) into local Postgres as a read-only replica
	automation/real_world.sh

real-world-demo:  ## with `make app` running on fresh state: run the Chinook story end to end in Chrome
	node automation/real_world_demo.cjs

penguins:  ## fetch Palmer Penguins (pinned, checksum-verified) for the datasets journey
	mkdir -p .synapseiq/external/penguins
	curl -sfL https://raw.githubusercontent.com/allisonhorst/palmerpenguins/8957207b78d6ccd1b4654a9dd9c9041b657478ab/inst/extdata/penguins.csv -o .synapseiq/external/penguins/penguins.csv
	echo "f204db2c753b0937caac3cb35258562c14f073e4bbc76be24b4c51ce22767a93  .synapseiq/external/penguins/penguins.csv" | shasum -a 256 -c -

datasets-check: penguins  ## with `make app` running: merge, CSV, ML prep and exports on real data vs SQL/pandas ground truth (32 checks)
	node tests/experience/datasets_journey.cjs
