"""In-memory status store. Never stores credentials."""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class StatusStore:
    last_backend: str = "none"
    last_reason: str = "no_request_yet"
    last_at: float | None = None
    last_error: str | None = None
    total_requests: int = 0
    backends: Counter[str] = field(default_factory=Counter)
    reasons: Counter[str] = field(default_factory=Counter)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, backend: str, reason: str = "ok", error: str | None = None) -> None:
        with self._lock:
            self.last_backend = backend
            self.last_reason = reason
            self.last_at = time.time()
            self.last_error = error
            self.total_requests += 1
            self.backends[backend] += 1
            self.reasons[reason] += 1

    def mark_interrupted(self, backend: str) -> None:
        """Flag that the last stream died after it had started.

        Does not count as a new request; it amends the one already recorded.
        """
        with self._lock:
            self.last_backend = backend
            self.last_reason = "stream_interrupted"
            self.last_error = "stream interrupted after first token"
            self.reasons["stream_interrupted"] += 1

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "last_backend": self.last_backend,
                "last_reason": self.last_reason,
                "last_at": self.last_at,
                "last_error": self.last_error,
                "total_requests": self.total_requests,
                "backends": dict(self.backends),
                "reasons": dict(self.reasons),
            }
