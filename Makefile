.PHONY: setup check dev container-up container-down test test-curator test-e2e test-metadata-e2e test-web evaluate fixture-acceptance judge-proof live-check real-data real-data-dev real-data-check

setup:
	uv venv --allow-existing --python 3.12 .venv/backend
	uv pip install --python .venv/backend/bin/python -r backend/requirements.txt pytest
	uv venv --allow-existing --python 3.12 .venv/curator
	uv pip install --python .venv/curator/bin/python -r curator/requirements.txt pytest
	uv venv --allow-existing --python 3.12 .venv/chat
	uv pip install --python .venv/chat/bin/python -r tests/experience/requirements.txt -r integrations/requirements.txt
	uv venv --allow-existing --python 3.12 .venv/azure
	uv pip install --python .venv/azure/bin/python -r tests/azure/requirements.txt

check:
	.venv/curator/bin/python -m automation.check fixture

dev: check
	.venv/curator/bin/python -m automation.dev

test-curator:
	.venv/curator/bin/python -m pytest -q tests/curator

test: test-curator
	.venv/backend/bin/python -m pytest -q tests/backend
	.venv/chat/bin/python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/experience
	.venv/azure/bin/python -m pytest -q tests/azure

test-e2e:
	.venv/curator/bin/python -m pytest -q tests/e2e/test_fixture_stack.py -k 'not test_semantic_pack_metadata_and_rejection'
	SYNAPSEIQ_RUN_EXPERIENCE_HTTP=1 .venv/chat/bin/python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/experience/test_live_fixture.py

test-metadata-e2e:
	.venv/curator/bin/python -m pytest -q tests/e2e/test_fixture_stack.py -k test_semantic_pack_metadata_and_rejection

test-web:
	node --test tests/experience/csv_export.test.mjs
	node tests/experience/web_smoke.cjs

evaluate:
	LOCAL_EVAL_TOKEN=$${LOCAL_EVAL_TOKEN:-dev-evaluator-compare} .venv/curator/bin/python -m eval.run_eval --policy --approval-fixtures

fixture-acceptance:
	bash automation/fixture_acceptance.sh "$${STATE:?Set STATE to a new evidence directory}" "$${PORT_BASE:-8120}"

judge-proof:
	bash automation/judge_proof.sh "$${STATE:?Set STATE to a new evidence directory}" "$${PORT_BASE:-8150}"

live-check:
	.venv/curator/bin/python -m automation.check azure
	.venv/curator/bin/python -m tests.e2e.live_verify

container-up:
	bash automation/container.sh up

container-down:
	bash automation/container.sh down

# Real public retail records (UCI Online Retail II, CC BY 4.0) on the local stack: no Azure needed.
REAL ?= .synapseiq/real
REAL_PORT_BASE ?= 8230
real-data:
	uv run -q --no-project --with openpyxl --with httpx python automation/real_data.py $(REAL)/catalog.json

real-data-dev: check
	@test -f $(REAL)/catalog.json || $(MAKE) real-data
	SYNAPSEIQ_FIXTURE_CATALOG=$(abspath $(REAL))/catalog.json SYNAPSEIQ_WORKSPACES_FILE=$(abspath $(REAL))/workspaces.json \
	SYNAPSEIQ_SPONSOR_TRACE=1 .venv/curator/bin/python -m automation.dev --state $(REAL)/state --port-base $(REAL_PORT_BASE)

real-data-check:
	.venv/chat/bin/python automation/real_data_check.py --catalog $(REAL)/catalog.json \
	  --backend http://127.0.0.1:$(REAL_PORT_BASE) --chat http://127.0.0.1:$$(($(REAL_PORT_BASE)+2)) \
	  --log $(REAL)/state/chat.log --report $(REAL)/report.json
