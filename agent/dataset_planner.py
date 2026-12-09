"""Turn "combine X from A with Y from B" into a dataset spec (backend/datasets.py), and read ML-prep requests.

The model only fills in the spec; the backend validates every name against the caller's own tables, refuses personal
columns and writes the SQL itself. Without LLM keys a rules fallback matches table names and shared key columns.
"""
from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

SPEC_GUIDE = """You design datasets by combining tables the user owns. Reply with one JSON object only:
{"name": "2-40 chars", "description": "one sentence",
 "combine": "join" | "union",
 "inputs": [{"alias": "short_lowercase", "workspace": "<workspace>", "table": "<schema.table>",
             "columns": ["col", ...],                       // omit when aggregating
             "filters": [{"column": "col", "op": "=|!=|>|>=|<|<=|in|not_null", "value": ...}],   // optional
             "aggregate": {"group_by": ["col"], "metrics": [{"op": "sum|count|avg|min|max|count_distinct", "column": "col", "as": "name"}]},
             "join": {"how": "left|inner|full|right", "on": [{"left": "<earlier alias>.<col>", "right": "<col of this input>"}]}}],
 "union_columns": [{"name": "out", "from": {"<alias>": "col or null"}}],   // union only, when names differ
 "key": {"type": "surrogate", "name": "<name>_id"} | {"type": "natural", "columns": ["col"]}}
Rules:
- Use only the workspaces, tables and columns listed. Never use withheld columns.
- The first input is the base (one row per entity, e.g. customers). Every later input of a join has "join".
- Joining a table with many rows per key (orders, invoices, lines) to a base: aggregate it first, grouped by the join
  column, so the result keeps one row per base row (e.g. sum of total as lifetime_value, count as orders).
- Union stacks tables with the same meaning (e.g. the same table in two databases); a "source" column is added.
- Default to a new surrogate key named <dataset>_id unless the user names a key that is unique.
- Pick the columns the request asks for; when vague, keep useful non-identifier columns.
"""


def catalog_text(sources: list[dict]) -> str:
    lines = []
    for s in sources:
        cols = ", ".join(f"{c['name']}:{c['type'].split(' ')[0]}" for c in s["columns"])
        hidden = f" (withheld: {', '.join(s['withheld'])})" if s.get("withheld") else ""
        lines.append(f"- workspace {s['workspace']} ({s['label']}) table {s['table']}: {cols}{hidden}")
    return "\n".join(lines)


async def llm_spec(request: str, sources: list[dict], problem: str | None = None, client=None) -> dict | None:
    from agent.llm_chain import AsyncChainClient, configured
    if not configured():
        return None
    client = client or AsyncChainClient(timeout=45)
    messages = [{"role": "system", "content": SPEC_GUIDE + "\nTables you may use:\n" + catalog_text(sources)},
                {"role": "user", "content": request}]
    if problem:
        messages.append({"role": "user", "content": f"The previous spec was rejected: {problem}. Fix it and reply with JSON only."})
    try:
        response = await client.chat.completions.create(messages=messages, temperature=0, max_tokens=1200,
                                                        response_format={"type": "json_object"})
        text = response.choices[0].message.content or ""
        spec = json.loads(text[text.find("{"): text.rfind("}") + 1])
        return spec if isinstance(spec, dict) else None
    except Exception as exc:  # noqa: BLE001 - any model failure falls back to rules
        log.warning("dataset llm plan failed: %s", type(exc).__name__)
        return None


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower())}


def rules_spec(request: str, sources: list[dict]) -> dict:
    """Keyword fallback: tables named in the request, joined on a shared *_id (or same-named) column."""
    words = _words(request)
    text = request.lower()
    named = re.search(r"(?:called|named)\s+[\"“']?([A-Za-z][A-Za-z0-9 _-]{1,39}?)[\"”']?(?:$|[.,;]| using| from| with)", request)
    hits = []
    for s in sources:
        short = s["table"].split(".", 1)[-1]
        label = s["label"].lower()
        score = (2 if short.rstrip("s") in words or short.replace("_", " ") in text else 0) + (1 if label in text else 0)
        if score >= 2 or (score and len(sources) <= 3):
            hits.append((text.find(short.rstrip("s")) if short.rstrip("s") in text else 999, s))
    hits = [s for _, s in sorted(hits, key=lambda h: h[0])][:4]
    if not hits:
        raise ValueError("I couldn't tell which tables to combine. Name them, for example “combine customer from Chinook "
                         "with population from World Bank”.")
    inputs, used = [], set()
    for i, s in enumerate(hits):
        alias = re.sub(r"[^a-z0-9]", "", s["table"].split(".", 1)[-1].lower())[:12] or f"t{i}"
        while alias in used:
            alias += str(i)
        used.add(alias)
        cols = [c["name"] for c in s["columns"]]
        item = {"alias": alias, "workspace": s["workspace"], "table": s["table"], "columns": cols}
        if i:
            pairs = None
            for prior in inputs:
                shared = [c for c in cols if c in prior["columns"]]
                best = [c for c in shared if c.endswith("_id")] or shared
                if best:
                    pairs = [{"left": f"{prior['alias']}.{best[0]}", "right": best[0]}]
                    break
            if pairs is None:
                same = all(set(cols) == set(p["columns"]) for p in inputs)
                if same:
                    return {"name": (named.group(1) if named else f"{hits[0]['table'].split('.')[-1]} combined")[:40],
                            "combine": "union", "inputs": [{k: v for k, v in x.items() if k != "join"} for x in inputs] + [item]}
                raise ValueError(f"{s['table']} shares no column with the other tables, so I can't tell how to join it. "
                                 "Say which columns match, for example “join on country”.")
            on = re.search(r"\bon\s+([a-z_][a-z0-9_]*)", text)
            if on and on.group(1) in cols and any(on.group(1) in p["columns"] for p in inputs):
                prior = next(p for p in inputs if on.group(1) in p["columns"])
                pairs = [{"left": f"{prior['alias']}.{on.group(1)}", "right": on.group(1)}]
            item["join"] = {"how": "inner" if "only matching" in text or "inner" in text else "left", "on": pairs}
        inputs.append(item)
    name = named.group(1).strip() if named else " ".join(s["table"].split(".", 1)[-1] for s in hits)[:40]
    if len(name) < 2:
        name = "Combined data"
    return {"name": name.title()[:40], "combine": "join", "inputs": inputs}


PREP = re.compile(r"\b(pre-?process|prepare|clean|ml[- ]ready|feature[s]?|for (?:a )?(?:ml|machine learning|model|training))\b", re.I)


def prep_options(request: str, columns: list[str]) -> dict:
    """Target and exclusions from 'prepare customer_360 for predicting lifetime value, without country'."""
    text = request.lower()
    norm = {c.replace("_", " "): c for c in columns} | {c: c for c in columns}
    target, asked = None, None
    m = re.search(r"(?:predict(?:ing)?|target(?: is)?|forecast(?:ing)?|label(?: is)?)\s+(?:the\s+)?([a-z0-9 _]+?)(?:$|[,.;]| without| except| excluding| using)", text)
    if m:
        want = asked = m.group(1).strip()
        target = norm.get(want) or next((c for k, c in norm.items() if want in k or k in want), None)
        if not target:  # every word of the request appears in one column name, e.g. "invoice amount"
            words = set(want.split())
            target = next((c for c in columns if words and words <= set(c.split("_"))), None)
    exclude = []
    m = re.search(r"(?:without|except|excluding|drop|ignore)\s+(.+)$", text)
    if m:
        for part in re.split(r",|\band\b", m.group(1)):
            part = part.strip(" .")
            if part in norm:
                exclude.append(norm[part])
    return {"target": target, "exclude": exclude, "asked": asked if not target else None}


def tidy_name(spec: dict, request: str) -> dict:
    """The user's own wording wins: "called Customer 360" names the dataset, whatever the model chose."""
    named = re.search(r"(?:called|named)\s+[\"“']?([A-Za-z][A-Za-z0-9 _-]{1,39}?)[\"”']?\s*(?:$|[.,;]| using| from| with)", request)
    name = named.group(1).strip() if named else str(spec.get("name") or "")
    if "_" in name and " " not in name:
        name = name.replace("_", " ").title()
    return {**spec, "name": name[:40]}
