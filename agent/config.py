from dataclasses import dataclass
from os import environ
from pathlib import Path
from urllib.parse import urlparse


@dataclass(frozen=True)
class Settings:
    backend_url: str
    curator_url: str | None
    state_path: Path
    demo: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        demo = environ.get("SYNAPSEIQ_MODE", "live") == "local"
        backend = environ.get("SYNAPSEIQ_BACKEND_URL", "http://127.0.0.1:8000" if demo else "")
        curator = environ.get("SYNAPSEIQ_CURATOR_URL")
        for label, value in (("SYNAPSEIQ_BACKEND_URL", backend), ("SYNAPSEIQ_CURATOR_URL", curator)):
            if label == "SYNAPSEIQ_CURATOR_URL" and not value:
                continue
            parsed = urlparse(value or "")
            if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.query or parsed.fragment:
                raise RuntimeError(f"{label} must be an HTTP(S) service URL.")
        return cls(
            backend.rstrip("/"),
            curator.rstrip("/") if curator else None,
            Path(environ.get("SYNAPSEIQ_CHAT_STATE", ".synapseiq/chat.sqlite3")),
            demo,
        )
