"""Workspace status and one-click isolated demo sandbox switching routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from noema.api.runtime import RuntimeHolder
from noema.workspace import build_workspace_status


def build_workspace_router(holder: RuntimeHolder) -> APIRouter:
    """Create APIRouter exposing workspace mode status and demo sandbox toggles."""
    router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])

    @router.get("/status")
    def get_workspace_status() -> dict[str, Any]:
        if holder.workspace_manager is not None:
            return holder.workspace_manager.status()
        return build_workspace_status(holder)

    @router.post("/demo/enable")
    def enable_demo_sandbox() -> dict[str, Any]:
        if holder.workspace_manager is None:
            raise HTTPException(status_code=400, detail="当前运行实例未启用工作区动态切换。")
        return holder.workspace_manager.enable_demo()

    @router.post("/demo/disable")
    def disable_demo_sandbox() -> dict[str, Any]:
        if holder.workspace_manager is None:
            raise HTTPException(status_code=400, detail="当前运行实例未启用工作区动态切换。")
        return holder.workspace_manager.disable_demo()

    @router.post("/demo/reset")
    def reset_demo_sandbox() -> dict[str, Any]:
        if holder.workspace_manager is None:
            raise HTTPException(status_code=400, detail="当前运行实例未启用工作区动态切换。")
        return holder.workspace_manager.reset_demo()

    return router
