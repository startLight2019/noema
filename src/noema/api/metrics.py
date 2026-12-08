"""Minimal Prometheus-format metrics without external dependencies."""

from __future__ import annotations

import threading
import time
from typing import ClassVar


class Metrics:
    """Thread-safe in-process counters for the Prometheus text endpoint."""

    _LABEL_CHARS: ClassVar[frozenset[str]] = frozenset(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, float] = {}
        self._started = time.monotonic()

    @classmethod
    def _format_name(cls, name: str, labels: dict[str, str] | None) -> str:
        if not labels:
            return name
        pairs = []
        for key, value in labels.items():
            safe_value = "".join(c if c in cls._LABEL_CHARS else "_" for c in str(value))
            pairs.append(f'{key}="{safe_value}"')
        return f"{name}{{{','.join(pairs)}}}"

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        with self._lock:
            key = self._format_name(name, labels)
            self._counters[key] = self._counters.get(key, 0.0) + value

    def observe_duration(self, route: str, seconds: float) -> None:
        """Cumulative duration and call count as counters (client computes histogram)."""
        self.inc("noema_query_duration_seconds_sum", {"route": route}, seconds)
        self.inc("noema_query_duration_seconds_count", {"route": route})

    def render(self) -> str:
        with self._lock:
            counter_items = sorted(self._counters.items())
        lines = [
            "# TYPE noema_uptime_seconds gauge",
            f"noema_uptime_seconds {time.monotonic() - self._started:.1f}",
        ]
        metric_types: dict[str, str] = {}
        for name, _value in counter_items:
            metric_types.setdefault(name.split("{")[0], "counter")
        for base, typ in sorted(metric_types.items()):
            lines.append(f"# TYPE {base} {typ}")
        for name, value in counter_items:
            lines.append(f"{name} {value:.6g}")
        return "\n".join(lines) + "\n"


metrics = Metrics()
