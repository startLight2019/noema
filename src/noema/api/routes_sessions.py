"""Session history API routes: list, restore, pin/rename, and delete."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder
from noema.core.models import UserContext


class SessionUpdateRequest(BaseModel):
    """Rename or pin/unpin a persisted chat session."""

    title: str | None = None
    is_pinned: bool | None = None


def _owner_scope(user_ctx: UserContext) -> str | None:
    return None if "ADMIN" in user_ctx.roles else user_ctx.user_id


def build_sessions_router(holder: RuntimeHolder, auth: AuthDeps | None = None) -> APIRouter:
    """Create APIRouter for persisted conversation history."""
    active_auth = auth or make_auth_deps(holder)
    router = APIRouter(
        prefix="/api/v1/sessions",
        tags=["sessions"],
        dependencies=[Depends(active_auth.require_non_embed_user)],
    )

    @router.get("")
    def list_sessions(request: Request) -> list[dict[str, Any]]:
        user_ctx: UserContext = request.state.user_context
        return [
            s.model_dump(mode="json")
            for s in holder.session_store.list_sessions(owner_user_id=_owner_scope(user_ctx))
        ]

    @router.get("/{session_id}")
    def get_session(session_id: str, request: Request) -> dict[str, Any]:
        user_ctx: UserContext = request.state.user_context
        detail = holder.session_store.get_session_detail(
            session_id, owner_user_id=_owner_scope(user_ctx)
        )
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
    def update_session(
        session_id: str,
        payload: SessionUpdateRequest,
        request: Request,
    ) -> dict[str, Any]:
        user_ctx: UserContext = request.state.user_context
        updated = holder.session_store.update_session(
            session_id,
            title=payload.title,
            is_pinned=payload.is_pinned,
            owner_user_id=_owner_scope(user_ctx),
        )
        if updated is None:
            raise HTTPException(status_code=404, detail=f"未找到会话 {session_id!r}")
        return updated.model_dump(mode="json")

    @router.delete("/{session_id}")
    def delete_session(session_id: str, request: Request) -> dict[str, Any]:
        user_ctx: UserContext = request.state.user_context
        if not holder.session_store.delete_session(
            session_id, owner_user_id=_owner_scope(user_ctx)
        ):
            raise HTTPException(status_code=404, detail=f"未找到会话 {session_id!r}")
        holder.orchestrator.sessions.pop(session_id, None)
        return {"ok": True, "id": session_id}

    return router
