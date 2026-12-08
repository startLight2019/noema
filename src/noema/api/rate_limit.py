"""In-memory per-user rate limiting for LLM-backed query entrypoints."""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque


class RateLimiter:
    """Sliding-window limiter keyed by user id. Limits = 0 disables enforcement."""

    def __init__(self, per_minute: int, window_seconds: float = 60.0) -> None:
        self.per_minute = per_minute
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    @classmethod
    def from_env(cls, default_per_minute: int = 60) -> RateLimiter:
        """Read NOEMA_RATE_LIMIT_PER_MIN (0 disables)."""
        raw = os.environ.get("NOEMA_RATE_LIMIT_PER_MIN", "").strip()
        try:
            per_minute = int(raw) if raw else default_per_minute
        except ValueError:
            per_minute = default_per_minute
        return cls(per_minute)

    def allow(self, key: str, *, now: float | None = None) -> bool:
        if self.per_minute <= 0:
            return True
        ts = time.monotonic() if now is None else now
        hits = self._hits[key]
        cutoff = ts - self.window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= self.per_minute:
            return False
        hits.append(ts)
        return True
