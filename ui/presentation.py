from datetime import UTC, datetime

from agent.verifier import safe


def approval_text(card):
    estimate = card.get("estimate") or {}
    parts = [f"**{safe(card.get('action') or card.get('tool') or 'Governed action')}**"]
    if isinstance(estimate, dict):
        cost = estimate.get("cost_usd", estimate.get("usd"))
        duration = estimate.get("seconds", estimate.get("duration_seconds"))
        if cost is not None:
            parts.append(f"Estimated cost: USD {safe(cost)}")
        if duration is not None:
            parts.append(f"Estimated duration: {safe(duration)} seconds")
    if card.get("estimated_cost") is not None:
        parts.append(f"Estimated cost: {safe(card.get('currency', ''))} {safe(card['estimated_cost'])}")
    if card.get("estimated_duration_seconds") is not None:
        parts.append(f"Estimated duration: {safe(card['estimated_duration_seconds'])} seconds")
    for name, key in (("Workspace", "workspace_id"), ("Scope", "scope"), ("Expires", "expires_at")):
        if card.get(key):
            value = card[key]
            if key == "expires_at" and type(value) in {float, int}:
                value = datetime.fromtimestamp(value, UTC).isoformat()
            parts.append(f"{name}: {safe(value)}")
    if card.get("scope") is None and (scopes := card.get("dataset_ids")):
        parts.append("Datasets: " + ", ".join(map(safe, scopes)))
    if card.get("correlation_id"):
        parts.append(f"Correlation: {safe(card['correlation_id'])}")
    parts.append(f"Approval: {safe(card['approval_id'])} · {safe(card.get('status', 'pending'))}")
    return "\n\n".join(parts)


def event_key(event):
    data = event.get("data", event)
    return str(event.get("id") or data.get("event_id") or data.get("job_id") or data.get("correlation_id") or "")


def event_text(event):
    data = event.get("data", event)
    kind = data.get("event_type") or data.get("event") or data.get("kind") or data.get("type")
    subject = (data.get("object") or data.get("dataset_id") or data.get("model_id")
               or data.get("object_id") or data.get("proposal_id"))
    title = data.get("title") or data.get("message")
    if not title:
        if kind in {"dataset.published", "dataset_published", "table_updated", "table_created", "dataset"}:
            title = "Dataset available"
        elif kind == "automation.digest":
            title = "Scheduled insight digest"
        elif kind and "drift" in kind:
            title = "Drift detected"
        else:
            title = str(kind or "Workspace activity").replace("_", " ").capitalize()
    parts = [str(title), str(subject or "")]
    if data.get("changes") and not subject:
        parts.extend(str(change.get("object_id", "")) for change in data["changes"] if isinstance(change, dict))
    if data.get("catalog_events") is not None:
        parts.append(f"Catalog events {data['catalog_events']}")
    if data.get("latest_accuracy") is not None:
        parts.append(f"Latest execution accuracy {data['latest_accuracy']:.1%}")
    if data.get("drift_score") is not None:
        parts.append(f"Drift score {data['drift_score']}")
    if data.get("source_run_id"):
        parts.append(f"Run {data['source_run_id']}")
    return " · ".join(safe(x) for x in parts if x)


ERRORS = {
    "sign_in_required": "Your connection expired. Sign out and sign back in to continue.",
    "forbidden": "Your account does not have access to this operation.",
    "curator_permission_denied": "Your account does not have access to Curator review for this workspace.",
    "workspace_unavailable": "This workspace is unavailable to your account.",
    "rate_limited": "The governed service is handling too many requests. Try again shortly.",
    "workspace_required": "Choose a workspace and try again.",
    "approval_unavailable": "This approval is no longer pending in this conversation.",
    "approval_pending": "This operation is still waiting for a decision.",
    "approval_conflict": "This approval already has a decision or has expired.",
    "report_unavailable": "This answer does not contain a verified tabular result.",
    "unauthorized": "Sign in to continue.",
    "request_pending": "Retry the active request before starting a new one.",
    "approval_expired": "This approval expired. Submit a new request.",
    "conflict": "This item changed during review. Refresh the list and try again.",
    "invalid_question": "Enter a question between 1 and 4,000 characters.",
    "operation_unavailable": "This operation is unavailable for the current deployment.",
    "service_unavailable": "The service is temporarily unavailable. Try again shortly.",
    "curator_unavailable": "The Curator service is unavailable.",
}


def error_text(exc):
    return ERRORS.get(getattr(exc, "code", ""), "The action could not be completed. Refresh and try again.")
