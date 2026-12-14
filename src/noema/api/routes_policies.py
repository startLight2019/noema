"""RBAC, RLS, and column-masking policy management API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from noema.adapters.storage.auth_store import RolePolicyConfig
from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder


def build_policies_router(
    holder: RuntimeHolder, auth: AuthDeps | None = None
) -> APIRouter:
    """Create APIRouter for runtime role policy listing, editing, and deletion."""
    active_auth = auth or make_auth_deps(holder)
    router = APIRouter(
        prefix="/api/v1/policies",
        tags=["policies"],
        dependencies=[Depends(active_auth.require_admin)],
    )

    @router.get("/roles")
    def list_roles() -> list[dict[str, Any]]:
        return [r.model_dump(mode="json") for r in holder.role_store.list_roles()]

    @router.put("/roles/{role_id}")
    def upsert_role(role_id: str, payload: RolePolicyConfig) -> dict[str, Any]:
        if payload.role_id != role_id:
            raise HTTPException(status_code=400, detail="路径 role_id 与请求体不一致。")
        saved = holder.role_store.save_role(payload)
        return saved.model_dump(mode="json")

    @router.delete("/roles/{role_id}")
    def delete_role(role_id: str) -> dict[str, Any]:
        if role_id == "ADMIN":
            raise HTTPException(status_code=400, detail="内置 ADMIN 管理员角色禁止删除。")
        if not holder.role_store.delete_role(role_id):
            raise HTTPException(status_code=404, detail=f"未找到角色 {role_id!r}。")
        return {"ok": True, "role_id": role_id}

    return router
