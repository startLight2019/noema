"""Live progress reporter emitting AG-UI CUSTOM progress events during a turn."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from noema.agent.schemas import AgUiEvent
from noema.core.models import QueryContract

Emit = Callable[[AgUiEvent], None]


def summarize_contract(contract: QueryContract) -> str:
    """Compact Chinese summary of a QueryContract for timeline details."""
    parts = [f"指标 {'、'.join(contract.metrics)}"]
    if contract.dimensions:
        parts.append(f"维度 {'、'.join(contract.dimensions)}")
    if contract.time_range is not None:
        parts.append(f"时间 {contract.time_range.start}~{contract.time_range.end}")
    if contract.filters:
        parts.append("筛选 " + "、".join(f"{f.field} {f.op} {f.value}" for f in contract.filters))
    return " · ".join(parts)


class ProgressReporter:
    """Records timeline steps, appends them to the turn events, and streams them live."""

    def __init__(self, events: list[AgUiEvent], emit: Emit | None = None) -> None:
        self._events = events
        self._emit = emit
        self._started: dict[str, float] = {}
        self._labels: dict[str, str] = {}

    def _publish(self, payload: dict[str, Any]) -> None:
        event = AgUiEvent(type="CUSTOM", payload={"name": "progress", **payload})
        self._events.append(event)
        if self._emit is not None:
            self._emit(event)

    def start(self, step: str, label: str, detail: str = "", attempt: int = 1) -> None:
        key = f"{step}:{attempt}"
        self._started[key] = time.perf_counter()
        self._labels[key] = label
        self._publish(
            {"step": step, "label": label, "detail": detail, "status": "running",
             "attempt": attempt, "duration_ms": 0}
        )

    def _finish(self, status: str, step: str, detail: str, attempt: int, label: str | None) -> None:
        key = f"{step}:{attempt}"
        began = self._started.pop(key, None)
        duration_ms = int((time.perf_counter() - began) * 1000) if began is not None else 0
        self._publish(
            {"step": step, "label": label or self._labels.get(key, step), "detail": detail,
             "status": status, "attempt": attempt, "duration_ms": duration_ms}
        )

    def done(self, step: str, detail: str = "", attempt: int = 1, label: str | None = None) -> None:
        self._finish("done", step, detail, attempt, label)

    def fail(self, step: str, detail: str, attempt: int = 1, label: str | None = None) -> None:
        self._finish("error", step, detail, attempt, label)

    def fail_running(self, detail: str) -> None:
        """Mark every still-running step as failed (used when an exception aborts the turn)."""
        for key in list(self._started):
            step, _, attempt = key.rpartition(":")
            self.fail(step, detail, attempt=int(attempt))

    def note(self, step: str, label: str, detail: str = "", attempt: int = 1) -> None:
        """Publish an instantaneous (already finished) informational step."""
        self._publish(
            {"step": step, "label": label, "detail": detail, "status": "done",
             "attempt": attempt, "duration_ms": 0}
        )


def stage_observer(prog: ProgressReporter, attempt: int = 1) -> Callable[[str, dict[str, Any]], None]:
    """Build a core executor observer that maps compile/execute stages onto timeline steps."""

    def _observe(stage: str, info: dict[str, Any]) -> None:
        if stage == "compiled":
            sql = str(info.get("sql", ""))
            preview = sql if len(sql) <= 220 else f"{sql[:220]}…"
            policies = info.get("policies") or []
            suffix = f" · 已注入行权限 {len(policies)} 条" if policies else ""
            prog.done("compile", f"{preview}{suffix}", attempt)
            prog.start("execute", f"在 {info.get('dialect', '')} 上只读执行查询", attempt=attempt)
        elif stage == "executed":
            prog.done(
                "execute",
                f"返回 {info.get('row_count', 0)} 行 · 数据库耗时 {info.get('ms', 0)}ms",
                attempt,
            )

    return _observe
