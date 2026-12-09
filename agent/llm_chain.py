"""One ordered chain of free-tier LLM keys, shared by the planner, the benchmark and Synapse model builds.

Order: GEMINI_API_KEY, GEMINI_API_KEY_2, GROQ_API_KEY, GROQ_API_KEY_2 (any may be missing). A request goes to the
first key that is not cooling down; on a rate limit, quota, auth, timeout or server error it moves to the next. A
key that was rate-limited is skipped until its Retry-After (or 60 s) passes. Both providers are reached through
their OpenAI-compatible endpoints, so tool calling and JSON responses work the same way on each.

Free-tier models by default (override per provider):
  SYNAPSEIQ_GEMINI_MODEL  default gemini-3.5-flash-lite
  SYNAPSEIQ_GROQ_MODEL    default openai/gpt-oss-120b
Keys are read from the environment (or <NAME>_FILE) and never logged or written anywhere.
"""
from __future__ import annotations

import logging
import re
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from openai import (APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, AuthenticationError, OpenAI,
                    PermissionDeniedError, RateLimitError)

log = logging.getLogger("synapseiq.llm")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GROQ_URL = "https://api.groq.com/openai/v1"
SLOTS = (("gemini-1", "GEMINI_API_KEY", "gemini"), ("gemini-2", "GEMINI_API_KEY_2", "gemini"),
         ("groq-1", "GROQ_API_KEY", "groq"), ("groq-2", "GROQ_API_KEY_2", "groq"))


@dataclass(frozen=True)
class Provider:
    name: str        # gemini-1, gemini-2, groq-1, groq-2 (safe to log)
    kind: str        # gemini | groq
    key: str
    base_url: str
    model: str


# With SYNAPSEIQ_DOTENV=1 (make app, the benchmark, Synapse model builds), keys are also read from the repo's ignored
# .env when the shell doesn't set them; nothing else in .env is touched. Tests, make dev and make evaluate don't set
# it, so they keep the deterministic planner and spend no quota.
DOTENV_NAMES = {f"{v}{suffix}" for v in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GROQ_API_KEY", "GROQ_API_KEY_2")
                for suffix in ("", "_FILE")} | {"SYNAPSEIQ_GEMINI_MODEL", "SYNAPSEIQ_GROQ_MODEL"}
DOTENV = Path(__file__).resolve().parents[1] / ".env"


def _dotenv() -> dict[str, str]:
    if os.environ.get("SYNAPSEIQ_DOTENV") != "1":
        return {}
    try:
        lines = DOTENV.read_text().splitlines()
    except OSError:
        return {}
    found = {}
    for line in lines:
        name, sep, value = line.strip().removeprefix("export ").partition("=")
        value = value.split(" #", 1)[0].strip().strip("'\"")
        if sep and name.strip() in DOTENV_NAMES and value:
            found[name.strip()] = value
    return found


def _env(variable: str, default: str = "") -> str:
    return os.environ.get(variable) or _dotenv().get(variable, default)


def _secret(variable: str) -> str:
    path = _env(f"{variable}_FILE")
    return (Path(path).expanduser().read_text().strip() if path else _env(variable)).strip()


def providers() -> list[Provider]:
    found = []
    for name, variable, kind in SLOTS:
        key = _secret(variable)
        if key:
            found.append(Provider(name, kind, key, GEMINI_URL if kind == "gemini" else GROQ_URL,
                                  _env(f"SYNAPSEIQ_{kind.upper()}_MODEL",
                                                 "gemini-3.5-flash-lite" if kind == "gemini" else "openai/gpt-oss-120b")))
    return found


def configured() -> bool:
    return bool(providers())


class _Cooldowns:
    def __init__(self):
        self.until: dict[str, float] = {}
        self.lock = threading.Lock()

    def ready(self, name):
        with self.lock:
            return self.until.get(name, 0) <= time.monotonic()

    def rest(self, name, seconds):
        with self.lock:
            self.until[name] = time.monotonic() + seconds


COOLDOWNS = _Cooldowns()
FALL_THROUGH = (RateLimitError, AuthenticationError, PermissionDeniedError, APITimeoutError, APIConnectionError)


def _extra(p: Provider) -> dict:
    """Per-provider token savers: gpt-oss reasons at low effort (its hidden reasoning tokens count against Groq's
    free-tier tokens-per-minute). SYNAPSEIQ_GROQ_REASONING=medium|high overrides."""
    if p.kind == "groq" and "gpt-oss" in p.model:
        return {"reasoning_effort": _env("SYNAPSEIQ_GROQ_REASONING", "low")}
    return {}


def _should_fall_through(exc) -> float | None:
    """Seconds to rest this key before reuse, or None if the error is the request's fault (don't retry)."""
    if isinstance(exc, RateLimitError) and re.search(r"exceeded your current quota|per day|RPD|daily", str(exc), re.I):
        return 3600  # a daily free-tier quota: rest the key for an hour, not a minute
    if isinstance(exc, RateLimitError):
        retry = exc.response.headers.get("retry-after") if exc.response is not None else None
        try:
            return min(float(retry), 600) if retry else 60
        except ValueError:
            return 60
    if isinstance(exc, (AuthenticationError, PermissionDeniedError)):
        return 600
    if isinstance(exc, (APITimeoutError, APIConnectionError)):
        return 15
    if isinstance(exc, APIStatusError) and (exc.status_code >= 500 or exc.status_code in (402, 404, 413)):
        return 30   # 404/413: model or request size not available on this provider; try the next one
    if isinstance(exc, APIStatusError) and exc.status_code == 400 and re.search(
            r"api[_ ]key|API_KEY_INVALID", str(exc), re.I):
        return 600  # Gemini reports a bad key as 400 rather than 401
    if isinstance(exc, APIStatusError) and exc.status_code == 400:
        return 0    # some parameters differ between providers; let the next provider try, don't rest the key
    return None


def _order():
    chain = providers()
    if not chain:
        raise RuntimeError("Set GEMINI_API_KEY, GEMINI_API_KEY_2, GROQ_API_KEY or GROQ_API_KEY_2.")
    ready = [p for p in chain if COOLDOWNS.ready(p.name)]
    return ready or chain  # everything cooling down: try in order anyway rather than fail without asking


class _Completions:
    def __init__(self, owner):
        self.owner = owner

    def create(self, **kwargs):
        return self.owner._create(kwargs)


class ChainClient:
    """Synchronous OpenAI-style client over the chain: client.chat.completions.create(...). `model` is per key."""

    def __init__(self, timeout: float = 60):
        self.timeout, self.last = timeout, None
        self.chat = type("Chat", (), {})()
        self.chat.completions = _Completions(self)
        self._clients: dict[str, OpenAI] = {}

    def _client(self, p: Provider):
        if p.name not in self._clients:
            self._clients[p.name] = OpenAI(base_url=p.base_url, api_key=p.key, timeout=self.timeout, max_retries=0)
        return self._clients[p.name]

    def _create(self, kwargs):
        error = None
        for p in _order():
            try:
                response = self._client(p).chat.completions.create(**{**kwargs, **_extra(p), "model": p.model})
                self.last = p.name
                return response
            except Exception as exc:  # noqa: BLE001 - classified below
                rest = _should_fall_through(exc)
                if rest is None:
                    raise
                COOLDOWNS.rest(p.name, rest) if rest else None
                log.warning("llm fallback from=%s reason=%s", p.name, type(exc).__name__)
                error = exc
        raise error


class _AsyncCompletions(_Completions):
    async def create(self, **kwargs):
        return await self.owner._create(kwargs)


class AsyncChainClient(ChainClient):
    def __init__(self, timeout: float = 60, http_client=None):
        super().__init__(timeout)
        self.http_client = http_client
        self.chat.completions = _AsyncCompletions(self)

    def _client(self, p: Provider):
        if p.name not in self._clients:
            self._clients[p.name] = AsyncOpenAI(base_url=p.base_url, api_key=p.key, timeout=self.timeout,
                                                max_retries=0, http_client=self.http_client)
        return self._clients[p.name]

    async def _create(self, kwargs):
        error = None
        for p in _order():
            try:
                response = await self._client(p).chat.completions.create(**{**kwargs, **_extra(p), "model": p.model})
                self.last = p.name
                return response
            except Exception as exc:  # noqa: BLE001
                rest = _should_fall_through(exc)
                if rest is None:
                    raise
                COOLDOWNS.rest(p.name, rest) if rest else None
                log.warning("llm fallback from=%s reason=%s", p.name, type(exc).__name__)
                error = exc
        raise error

    async def close(self):
        for client in self._clients.values():
            await client.close()


def synapse_envs() -> list[tuple[str, dict]]:
    """Environment for `synapse build --local` per key, in chain order (Gemini through Synapse's `custom`
    OpenAI-compatible provider, Groq through its built-in `groq` provider)."""
    out = []
    for p in providers():
        if p.kind == "gemini":
            env = {"SYNAPSE_LLM_PROVIDER": "custom", "SYNAPSE_LLM_BASE_URL": p.base_url.rstrip("/"),
                   "SYNAPSE_LLM_MODEL": p.model, "SYNAPSE_LLM_API_KEY": p.key}
        else:
            env = {"SYNAPSE_LLM_PROVIDER": "groq", "SYNAPSE_LLM_MODEL": p.model, "GROQ_API_KEY": p.key}
        out.append((p.name, env))
    return out
