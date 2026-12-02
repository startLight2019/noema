"""Session history API routes: list, restore, pin/rename, and delete."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from noema.api.runtime import RuntimeHolder


class SessionUpdateRequest(BaseModel):
    """Rename or pin/unpin a persisted chat session."""

    title: str | None = None
    is_pinned: bool | None = None


def build_sessions_router(holder: RuntimeHolder) -> APIRouter:
    """Create APIRouter for persisted conversation history."""
    router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])

    @router.get("")
    def list_sessions() -> list[dict[str, Any]]:
        return [s.model_dump(mode="json") for s in holder.session_store.list_sessions()]

    @router.get("/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        detail = holder.session_store.get_session_detail(session_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"未找到会话 {session_id!r}")
        summary, state, turns = detail
        if state is not None:
            holder.orchestrator.sessions[session_id] = state
        return {
            "session": summary.model_dump(mode="json"),
            "turns": [t.model_dump(mode="json") for t in turns],
        }

    @router.patch("/{session_id}")
    def update_session(session_id: str, payload: SessionUpdateRequest) -> dict[str, Any]:
        updated = holder.session_store.update_session(
            session_id, title=payload.title, is_pinned=payload.is_pinned
        )
        if updated is None:
            raise HTTPException(status_code=404, detail=f"未找到会话 {session_id!r}")
        return updated.model_dump(mode="json")

    @router.delete("/{session_id}")
    def delete_session(session_id: str) -> dict[str, Any]:
        holder.orchestrator.sessions.pop(session_id, None)
        if not holder.session_store.delete_session(session_id):
            raise HTTPException(status_code=404, detail=f"未找到会话 {session_id!r}")
        return {"ok": True, "id": session_id}

    return router
