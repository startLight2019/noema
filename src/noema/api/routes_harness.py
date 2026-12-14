"""Harness regression API routes and Trace-to-Feedback calibration closing loop."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from noema.agent.harness import run_deterministic_harness
from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder


def build_harness_router(
    holder: RuntimeHolder, auth: AuthDeps | None = None
) -> APIRouter:
    """Create APIRouter exposing behavioral Harness gating and trace promotion."""
    active_auth = auth or make_auth_deps(holder)
    router = APIRouter(
        prefix="/api/v1/harness",
        tags=["harness"],
        dependencies=[Depends(active_auth.require_admin)],
    )

    @router.post("/run")
    def run_harness_suite() -> dict[str, Any]:
        return run_deterministic_harness()

    @router.post("/traces/{trace_id}/to-feedback")
    def send_trace_to_feedback(trace_id: str) -> dict[str, Any]:
        recent = holder.trace_recorder.list_recent(limit=100, only_errors=False)
        target = next((item for item in recent if item.trace_id == trace_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"未找到诊断轨迹 {trace_id!r}")
        note = (
            f"Harness 错题转入 | 模型: {target.model} | "
            f"原因: {target.error_detail.summary if target.error_detail else target.status}"
        )
        fb = holder.store.add_feedback(
            session_id=target.session_id,
            question=target.question,
            sql=target.sql,
            contract=None,
            note=note,
        )
        return {"ok": True, "feedback": fb.model_dump(mode="json")}

    return router
