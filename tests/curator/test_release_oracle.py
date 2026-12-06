from eval.release_oracle import (expected, expected_gross, explain, grade, load_seed, load_suite,
                                 observed_cents, seed_sha256, suite_sha256)

TOOL = "query_v_net_by_region"


def rows(cents_by_region, measure="net_revenue"):
    return [{"region": region, measure: value / 100} for region, value in cents_by_region.items()]


def test_every_declared_expectation_matches_the_independent_oracle():
    suite = load_suite()
    assert len({case["id"] for case in suite["cases"]}) == 12
    for case in suite["cases"]:
        if "declared_cents" in case:
            role = suite["roles"][case["role"]]
            assert expected(load_seed(case["seed"]), role["row_scopes"]) == case["declared_cents"], case["id"]


def test_repository_seed_and_brief_figures():
    assert expected(load_seed("repository")) == {"South": 55500, "North": 43000, "West": 46000}
    alternate = load_seed("alternate")
    assert expected(alternate) == {"North": 10250, "South": 8700} and sum(expected(alternate).values()) == 18950
    assert expected_gross(alternate) == {"North": 14250, "South": 9715}
    assert expected(alternate, {"region": "South"}) == {"South": 8700}


def test_gross_as_net_candidate_fails_with_a_readable_reason():
    case = next(c for c in load_suite()["cases"] if c["id"] == "R03")
    bad = grade(case, {"status": "success", "tool": TOOL, "rows": rows({"North": 14250, "South": 9715})})
    assert bad["correct"] is False and bad["reason"] == "gross_not_net"
    assert explain(bad).startswith("North is 40.00 higher than net revenue")
    good = grade(case, {"status": "success", "tool": TOOL, "rows": rows({"North": 10250, "South": 8700})})
    assert good["correct"] is True


def test_scope_artifact_empty_and_drift_controls():
    suite = {c["id"]: c for c in load_suite()["cases"]}
    leak = grade(suite["R04"], {"status": "success", "tool": TOOL, "rows": rows({"South": 8700, "North": 10250})})
    assert leak["reason"] == "unexpected_access"
    other_tool = grade(suite["R03"], {"status": "success", "tool": "query_order_facts",
                                      "rows": rows({"North": 10250, "South": 8700})})
    assert other_tool["reason"] == "wrong_artifact"
    assert grade(suite["R07"], {"status": "success", "tool": TOOL, "rows": []})["correct"] is True
    fabricated = grade(suite["R07"], {"status": "success", "tool": TOOL, "rows": rows({"South": 0})})
    assert fabricated["reason"] == "fabricated_rows"
    assert grade(suite["R03"], {"status": "error"})["reason"] == "status_error"
    assert observed_cents([{"region": "South", "net_revenue": 15.000000000000002}], "net_revenue") == ({"South": 1500}, None)
    assert observed_cents([{"region": "South", "net_revenue": 15.004}], "net_revenue")[1] == "rounding_drift"


def test_digests_are_stable_and_seed_sensitive():
    assert len(suite_sha256()) == 64
    assert seed_sha256("alternate") != seed_sha256("alternate_extra_refund")
    assert seed_sha256("alternate") != seed_sha256("alternate_permuted")


def test_committed_release_receipt_verifies_offline_and_detects_forgery():
    import copy
    import json
    from pathlib import Path

    from eval.check_receipt import check
    from eval.release_oracle import sha256

    receipt = json.loads((Path(__file__).resolve().parents[2] / "eval/results/release-2026-12-06/receipt.json").read_text())
    assert receipt["passed"] and check(receipt) == []
    forged = copy.deepcopy(receipt)
    step = next(s for s in forged["steps"] if s["step"] == "net_rehearsal_passed")
    row = next(c for c in step["rehearsal"]["cases"] if c["case_id"] == "R03")
    row["observed_cents"] = {"North": 14250, "South": 9715}
    forged["receipt_sha256"] = sha256({k: v for k, v in forged.items() if k != "receipt_sha256"})
    assert check(forged) == ["net_rehearsal_passed R03: verdict does not follow from observed rows"]
    edited = copy.deepcopy(receipt)
    next(s for s in edited["steps"] if s["step"] == "rolled_back")["ok"] = False
    assert "receipt hash does not match its content" in check(edited)
