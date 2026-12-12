"""Environment-driven configuration for the Failboat router.

Every setting is prefixed with ``FAILBOAT_`` so the daemon can coexist with
other services on the same machine.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    return os.environ.get("FAILBOAT_" + name, default)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get("FAILBOAT_" + name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get("FAILBOAT_" + name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_csv(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get("FAILBOAT_" + name)
    if raw is None:
        return default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _env_ints(name: str, default: tuple[int, ...]) -> tuple[int, ...]:
    raw = os.environ.get("FAILBOAT_" + name)
    if raw is None:
        return default
    values = tuple(int(p.strip()) for p in raw.split(",") if p.strip().isdigit())
    return values or default


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Use :meth:`from_env` in production."""

    primary_base_url: str = "https://api.openai.com/v1"
    primary_model: str = "gpt-4o-mini"
    local_base_url: str = "http://localhost:11434/v1"
    local_model: str = "qwen2.5:1.5b"
    first_token_timeout: float = 8.0
    local_first_token_timeout: float = 120.0
    connect_timeout: float = 3.0
    # Max silence between chunks once a stream has started. Deliberately much
    # longer than first_token_timeout so slow-thinking models are not cut off.
    stream_idle_timeout: float = 60.0
    # Max wait for a complete non-streaming (stream=false) cloud response.
    request_timeout: float = 60.0
    fallback_statuses: tuple[int, ...] = (401, 403, 408, 429, 500, 502, 503, 504)
    allowed_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    )
    skip_primary_without_key: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            primary_base_url=_env("PRIMARY_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            primary_model=_env("PRIMARY_MODEL", "gpt-4o-mini"),
            local_base_url=_env("LOCAL_BASE_URL", "http://localhost:11434/v1").rstrip("/"),
            local_model=_env("LOCAL_MODEL", "qwen2.5:1.5b"),
            first_token_timeout=_env_float("FIRST_TOKEN_TIMEOUT", 8.0),
            local_first_token_timeout=_env_float("LOCAL_FIRST_TOKEN_TIMEOUT", 120.0),
            connect_timeout=_env_float("CONNECT_TIMEOUT", 3.0),
            stream_idle_timeout=_env_float("STREAM_IDLE_TIMEOUT", 60.0),
            request_timeout=_env_float("REQUEST_TIMEOUT", 60.0),
            fallback_statuses=_env_ints("FALLBACK_STATUSES", (401, 403, 408, 429, 500, 502, 503, 504)),
            allowed_origins=_env_csv(
                "ALLOWED_ORIGINS",
                (
                    "http://localhost:5173",
                    "http://127.0.0.1:5173",
                    "http://localhost:8000",
                    "http://127.0.0.1:8000",
                ),
            ),
            skip_primary_without_key=_env_bool("SKIP_PRIMARY_WITHOUT_KEY", True),
        )
