"""Group opt-in failures and draft structured changes from reviewed retail sources."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone

STOP = set("a an each the did does do is me in for show or of by on was as to what my".split())
ALIASES = {
    "refunds": "refund", "returns": "refund", "refunded": "refund",
    "earnings": "revenue", "income": "revenue", "sales": "revenue",
    "regional": "region", "regions": "region", "profit": "net",
}
NET_TERMS = {"net", "refund", "after", "minus"}


def words(value: str) -> set[str]:
    value = re.sub(r"[^\s]+@[^\s]+|https?://[^\s]+|[0-9a-f]{16,}", " ", value.lower())
    return {ALIASES.get(word, word) for word in re.findall(r"[a-z][a-z_]+", value)} - STOP


def event_time(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    return datetime.fromisoformat(value) if value else datetime.min.replace(tzinfo=timezone.utc)


def signals(questions: list[dict], feedback: list[dict], slow_ms: int) -> list[dict]:
    reviews: dict[str, list[dict]] = {}
    for record in feedback:
        review = record["data"]
        if review.get("rating") in (-1, "down", "negative") or review.get("correction"):
            reviews.setdefault(review.get("question_id", ""), []).append(review)
    joins: Counter = Counter()
    for record in questions:
        data = record["data"]
        sources = tuple(sorted({source for source in data.get("sources", data.get("source") or []) if isinstance(source, str)}))
        if len(sources) >= 2:
            joins[sources] += 1
    result = []
    previous = {}
    for record in sorted(questions, key=lambda row: event_time(row.get("created_at"))):
        data = record["data"]
        if not data.get("question"):
            continue
        notes = reviews.get(record["id"], [])
        token_set = words(data["question"])
        actor = record.get("actor")
        timestamp = record.get("created_at")
        rephrased = False
        if actor and timestamp and actor in previous:
            old_time, old_tokens = previous[actor]
            try:
                separation = (event_time(timestamp) - event_time(old_time)).total_seconds()
                rephrased = 0 <= separation <= 120 and old_tokens != token_set and similarity(
                    token_set, old_tokens
                ) >= 0.55
            except ValueError:
                pass
        if actor and timestamp:
            previous[actor] = timestamp, token_set
        sources = tuple(sorted({source for source in data.get("sources", data.get("source") or []) if isinstance(source, str)}))
        status = data.get("status")
        reasons = sorted(key for key, condition in {
            "feedback": bool(notes),
            "verifier_retry": data.get("retries", max(0, (data.get("attempts") or 1) - 1)) > 0,
            "failed": status in {"error", "empty", "failed", "retried", "clarification", "needs_clarification"},
            "slow": (data.get("latency_ms") or 0) >= slow_ms,
            "repeated_join": joins[sources] >= 2,
            "rephrased": rephrased,
        }.items() if condition)
        if reasons:
            corrections = " ".join(str(note.get("correction") or "") for note in notes)
            result.append({
                "id": record["id"],
                "terms": words(f"{data['question']} {corrections}"),
                "reasons": reasons,
                "sources": list(sources),
                "dataset_ids": [item for item in data.get("dataset_ids", []) if isinstance(item, str)],
            })
    return result


def similarity(left: set, right: set) -> float:
    return len(left & right) / len(left | right) if left or right else 0.0


def cluster(items: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for item in items:
        overlaps = [(sum(similarity(item["terms"], peer["terms"]) for peer in group) / len(group), group)
                    for group in groups]
        match, group = max(overlaps, default=(0, []), key=lambda pair: pair[0])
        if match >= 0.25:
            group.append(item)
        else:
            groups.append([item])
    return [group for group in groups if len(group) >= 2]


def diagnose(group: list[dict], sources: set[str]) -> list[dict]:
    evidence = sorted(item["id"] for item in group)
    base = {"evidence_ids": evidence, "dataset_ids": sorted({
        value for item in group for value in item["dataset_ids"]
    }), "signal_counts": dict(Counter(reason for item in group for reason in item["reasons"]))}
    terms = set().union(*(item["terms"] for item in group))
    if "revenue" in terms and NET_TERMS & terms and "curated.order_facts" in sources:
        candidates = [
            {"type": "glossary", "key": "net revenue", "definition": {
                "term": "net revenue", "definition": "Order amount less refunds, at order grain.",
                "sql_expression": "SUM(net_amount)", "object_name": "curated.order_facts",
            }},
            {"type": "description", "key": "curated.order_facts.net_amount", "definition": {
                "object_name": "curated.order_facts", "column_name": "net_amount",
                "description": "Order amount minus total refunds for the order. Sum for net revenue.",
            }},
        ]
        if "region" in terms:
            candidates.insert(0, {"type": "view", "key": "v_net_by_region", "definition": {
                "source": "curated.order_facts", "group_by": ["region"],
                "metrics": {"net_revenue": ["sum", "net_amount"]},
            }})
        return [{**base, **candidate} for candidate in candidates]
    if {"revenue", "gross"} <= terms and "curated.order_facts" in sources:
        return [{**base, "type": "glossary", "key": "gross revenue", "definition": {
            "term": "gross revenue", "definition": "Order amount before refunds.",
            "sql_expression": "SUM(order_amount)", "object_name": "curated.order_facts",
        }}]
    return []
