from dataclasses import dataclass, field
from typing import Any

Record = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Actor:
    """Unscoped channel identity. Gateway resolves the workspace-scoped actor."""
    id: str
    token: str = field(repr=False)
    tenant: str | None = None
    demo_role: str | None = None


class ServiceError(Exception):
    def __init__(self, code: str, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
