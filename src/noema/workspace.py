"""Workspace lifecycle manager coordinating clean workspace and demo sandbox swaps."""

from __future__ import annotations

import logging
import shutil
import threading
from pathlib import Path
from typing import Any, Literal

from noema.api.pulse_scheduler import PulseScheduler
from noema.workspace_bundle import (
    EMPTY_DOMAIN,
    UnconfiguredAdapter,
    WorkspaceBundle,
    build_workspace_bundle,
    format_datasource_label,
    select_clean_adapter,
)

__all__ = [
    "EMPTY_DOMAIN",
    "UnconfiguredAdapter",
    "WorkspaceBundle",
    "WorkspaceManager",
    "build_workspace_bundle",
    "build_workspace_status",
    "format_datasource_label",
    "select_clean_adapter",
]

_logger = logging.getLogger("noema.workspace")


def _close_resource(obj: Any) -> None:
    for method in ("dispose", "close"):
        fn = getattr(obj, method, None)
        if callable(fn):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001 - best-effort cleanup on hot swap
                _logger.debug("关闭工作区资源失败 (%s): %s", type(obj).__name__, exc)
            return
    conn = getattr(obj, "_conn", None)
    if conn is not None and callable(getattr(conn, "close", None)):
        try:
            conn.close()
        except Exception as exc:  # noqa: BLE001 - best-effort cleanup on hot swap
            _logger.debug("关闭 SQLite 连接失败 (%s): %s", type(obj).__name__, exc)


def build_workspace_status(holder: Any) -> dict[str, Any]:
    """Summarize active workspace mode and onboarding readiness for UI/API."""
    is_configured = bool(getattr(holder.adapter, "is_configured", True))
    return {
        "workspace_mode": getattr(holder, "workspace_mode", "clean"),
        "has_datasource": bool(holder.datasource_label) and is_configured,
        "has_semantic_model": len(holder.domain.datasets) > 0,
        "has_llm": holder.llm_mode == "llm",
        "domain": holder.domain.domain,
        "datasource": holder.datasource_label,
        "active_model": holder.active_model,
        "llm_mode": holder.llm_mode,
    }


class WorkspaceManager:
    """Thread-safe switcher between clean user workspace and isolated demo sandbox."""

    def __init__(self, *, data_dir: Path, retriever: Any = None) -> None:
        self.data_dir = data_dir
        self.retriever = retriever
        self.holder: Any = None
        self.resolver: Any = None
        self._lock = threading.Lock()

    def status(self) -> dict[str, Any]:
        assert self.holder is not None
        return build_workspace_status(self.holder)

    def _switch_to(
        self, target_mode: Literal["clean", "demo"], *, reset_sandbox: bool = False
    ) -> dict[str, Any]:
        holder = self.holder
        assert holder is not None
        with self._lock:
            if holder.pulse_scheduler is not None:
                holder.pulse_scheduler.stop()
            for obj in (
                holder.adapter,
                holder.store,
                holder.board_store,
                holder.role_store,
                holder.session_store,
                holder.audit_store,
            ):
                _close_resource(obj)
            if reset_sandbox:
                shutil.rmtree(self.data_dir / "demo_sandbox", ignore_errors=True)

            bundle = build_workspace_bundle(
                target_mode,
                data_dir=self.data_dir,
                datasource_store=holder.datasource_store,
                retriever=self.retriever,
            )
            holder.workspace_mode = bundle.mode
            holder.domain = bundle.domain
            holder.adapter = bundle.adapter
            holder.datasource_label = bundle.datasource_label
            holder.store = bundle.store
            holder.board_store = bundle.board_store
            holder.doc_index = bundle.doc_index
            holder.role_store = bundle.role_store
            holder.session_store = bundle.session_store
            holder.audit_store = bundle.audit_store
            holder.trace_recorder = bundle.trace_recorder
            holder.orchestrator.knowledge = bundle.knowledge
            holder.orchestrator.sessions.clear()
            holder.freshness_cache.invalidate()
            if self.resolver is not None and hasattr(self.resolver, "store"):
                self.resolver.store = bundle.role_store
            holder.pulse_scheduler = PulseScheduler(holder)
            _logger.info("[WORKSPACE] 已切换工作区模式 mode=%s domain=%s", bundle.mode, bundle.domain.domain)
            return build_workspace_status(holder)

    def enable_demo(self) -> dict[str, Any]:
        return self._switch_to("demo")

    def disable_demo(self) -> dict[str, Any]:
        return self._switch_to("clean")

    def reset_demo(self) -> dict[str, Any]:
        return self._switch_to("demo", reset_sandbox=True)
