"""The functions Synapse Custom mode composes into `governed_answer` (composed/answer_pipeline.py)."""
import os

import pytest

pytestmark = pytest.mark.skipif(os.getenv("SYNAPSEIQ_RUN_EXPERIENCE_HTTP") != "1",
                                reason="needs a running fixture stack (make dev)")


def test_governed_answer_reads_under_the_callers_scope_and_never_acts(monkeypatch):
    from composed.answer_pipeline import governed_answer
    monkeypatch.setenv("SYNAPSEIQ_BACKEND_URL", os.getenv("SYNAPSEIQ_TEST_BACKEND_URL", "http://127.0.0.1:8000"))
    monkeypatch.setenv("SYNAPSEIQ_TOKEN", "dev-south")
    answer = governed_answer("Net revenue by region", "retail")
    assert answer["status"] == "answered" and {r["region"] for r in answer["rows"]} == {"South"}
    assert answer["receipt"]["policy"]["row_scope"] == {"region": "South"} and len(answer["receipt"]["digest"]) == 16
    assert governed_answer("Retrain the return model", "retail")["status"] == "action_not_supported"
    assert governed_answer("hello", "retail")["status"] == "clarification"
    monkeypatch.setenv("SYNAPSEIQ_TOKEN", "invalid")
    with pytest.raises(Exception):
        governed_answer("Net revenue by region", "retail")
