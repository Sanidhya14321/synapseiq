"""Independent oracle for the reviewed net-revenue-by-region release.

Expected values come only from raw synthetic orders and refunds (the repository seed in
mcp_server/fixtures/catalog.json, or a frozen alternate seed in eval/release/seeds.json). The oracle
never calls the view compiler, curated.order_facts, generated tools or response SQL. Money is integer
cents: gross is counted once per order, refunds are summed per order, orders without refunds keep
full gross, and order nets are summed by region.
"""
from __future__ import annotations

import hashlib
import json
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE_PATH = ROOT / "eval/release/suite.json"
SEEDS_PATH = ROOT / "eval/release/seeds.json"
REPOSITORY_CATALOG = ROOT / "mcp_server/fixtures/catalog.json"
# Observed float values must sit within this many cents of an exact cent (no rounding drift).
DRIFT_CENTS = Decimal("0.0001")


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256(value) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else canonical(value)).hexdigest()


def cents(amount) -> int:
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


def load_suite() -> dict:
    return json.loads(SUITE_PATH.read_text())


def suite_sha256() -> str:
    return sha256(SUITE_PATH.read_bytes())


def load_seed(name: str) -> dict:
    """Raw seed rows: {"orders": [...], "returns": [...]} in the repository's column order."""
    if name == "repository":
        datasets = {d["name"]: d for d in json.loads(REPOSITORY_CATALOG.read_text())["retail"]["datasets"]
                    if d["schema"] == "curated"}
        return {"orders": datasets["orders"]["rows"], "returns": datasets["returns"]["rows"]}
    return json.loads(SEEDS_PATH.read_text())[name]


def seed_sha256(name: str) -> str:
    return sha256(load_seed(name))


def expected(seed: dict, row_scopes: dict | None = None) -> dict[str, int]:
    """Net cents by region for the rows a caller with `row_scopes` may see."""
    refunds: dict[tuple, int] = {}
    for _return_id, order_id, _date, _reason, refund, region in seed["returns"]:
        key = (order_id, region)
        refunds[key] = refunds.get(key, 0) + cents(refund)
    region_scope = (row_scopes or {}).get("region")
    totals: dict[str, int] = {}
    for order_id, _customer, _date, _category, region, amount in seed["orders"]:
        if region_scope and region != region_scope:
            continue
        net = cents(amount) - refunds.get((order_id, region), 0)
        totals[region] = totals.get(region, 0) + net
    return totals


def expected_gross(seed: dict, row_scopes: dict | None = None) -> dict[str, int]:
    """What the gross-as-net candidate would report; used only to explain a failure."""
    region_scope = (row_scopes or {}).get("region")
    totals: dict[str, int] = {}
    for _order_id, _customer, _date, _category, region, amount in seed["orders"]:
        if not region_scope or region == region_scope:
            totals[region] = totals.get(region, 0) + cents(amount)
    return totals


def observed_cents(rows: list, measure: str) -> tuple[dict[str, int] | None, str | None]:
    """Canonicalize observed rows to {region: cents}; reject drift, duplicates and malformed rows."""
    result: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"region", measure}:
            return None, "wrong_shape"
        value = row[measure]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None, "wrong_rows"
        exact = Decimal(repr(value)) * 100
        rounded = exact.quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
        if abs(exact - rounded) > DRIFT_CENTS:
            return None, "rounding_drift"
        if row["region"] in result:
            return None, "duplicate_region"
        result[row["region"]] = int(rounded)
    return result, None


def grade(case: dict, observed: dict) -> dict:
    """Grade one execution. `observed` carries status, rows, tool, artifact and scope from real traces."""
    suite = load_suite()
    role = suite["roles"][case["role"]]
    seed = load_seed(case["seed"])
    want = expected(seed, role["row_scopes"])
    if "declared_cents" in case and case["declared_cents"] != want:
        # The frozen declaration and the oracle disagree: the suite itself is broken.
        return {"correct": False, "reason": "oracle_declaration_mismatch", "expected_cents": want}
    base = {"expected_cents": want, "case_id": case["id"], "role": case["role"]}
    if observed.get("status") != "success":
        return {**base, "correct": False, "reason": "not_executed" if observed.get("status") is None
                else f"status_{observed.get('status')}"}
    if observed.get("tool") != suite["tool"]:
        return {**base, "correct": False, "reason": "wrong_artifact"}
    got, problem = observed_cents(observed.get("rows") or [], suite["measure"])
    if problem:
        return {**base, "correct": False, "reason": problem}
    base["observed_cents"] = got
    allowed = set(role["row_scopes"].values())
    if allowed and set(got) - allowed:
        return {**base, "correct": False, "reason": "unexpected_access"}
    if case["expect"] == "empty":
        return {**base, "correct": got == {}, "reason": None if got == {} else "fabricated_rows"}
    if got != want:
        reason = "wrong_rows"
        if got == expected_gross(seed, role["row_scopes"]):
            reason = "gross_not_net"
        return {**base, "correct": False, "reason": reason}
    return {**base, "correct": True, "reason": None}


def explain(result: dict) -> str | None:
    """Human-readable blocked reason computed from real expected/observed values."""
    if result.get("correct") or "observed_cents" not in result:
        return None
    parts = []
    for region in sorted(set(result["expected_cents"]) | set(result["observed_cents"])):
        want, got = result["expected_cents"].get(region), result["observed_cents"].get(region)
        if want != got:
            if want is None:
                parts.append(f"{region} appears but should not ({got / 100:.2f})")
            elif got is None:
                parts.append(f"{region} is missing (expected {want / 100:.2f})")
            else:
                direction = "higher" if got > want else "lower"
                parts.append(f"{region} is {abs(got - want) / 100:.2f} {direction} than net revenue "
                             f"({got / 100:.2f} observed, {want / 100:.2f} expected)")
    return "; ".join(parts) or None
