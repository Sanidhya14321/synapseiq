# Security policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's **Security → Report a vulnerability** (private vulnerability reporting) on this repository. Don't use public issues. Include the affected component, steps to reproduce, and impact. You can expect an acknowledgement within 5 business days.

## Scope

Reports we especially want:

- Bypass of MCP tool policy, row scoping, PII column filtering or role checks (`mcp_server/`, `backend/`)
- SQL guard escapes in `mcp_server/query.py`: writes, cross-tenant reads, or reads of columns the caller can't see
- Curator publication without reviewer approval, or rollback suppression
- Token or secret exposure in logs, responses, Curator proposals, or the PII scrubber (`backend/records.py`)
- Prompt injection that leads to a governed action without human approval

Fixture mode (`SYNAPSEIQ_PROFILE=fixture`) uses synthetic data and a published demo password (`local-demo`). It is not a security boundary. Never expose it beyond loopback.

## Supported versions

Only the latest `main` gets security fixes.
