"""Governance API routes: semantic YAML sync, feedback calibration queue, and trusted assets."""

from __future__ import annotations

from typing import Any

import yaml
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError

from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder
from noema.core.analytics import build_xlsx_workbook_bytes
from noema.core.models import QueryContract, SemanticDomain
from noema.core.semantic import dump_semantic_domain
from noema.core.trusted_assets import GoldenExample


class SemanticYamlUpdateRequest(BaseModel):
    """Payload to validate and hot-reload a SemanticDomain YAML document."""

    yaml_text: str = Field(min_length=1)


class FeedbackCreateRequest(BaseModel):
    """Payload submitted when a user flags an inaccurate or noteworthy query."""

    session_id: str = Field(default="default", min_length=1)
    question: str = Field(min_length=1)
    sql: str = ""
    contract: QueryContract | None = None
    note: str = ""


class PromoteFeedbackRequest(BaseModel):
    """Optional override contract and note when approving a feedback item."""

    contract: QueryContract | None = None
    note: str = ""


class SwitchModelRequest(BaseModel):
    """Payload to switch the active LLM model at runtime."""

    model: str = Field(min_length=1)


def build_governance_router(holder: RuntimeHolder, auth: AuthDeps | None = None) -> APIRouter:
    """Create APIRouter for semantic editing, feedback calibration, and trusted assets."""
    active_auth = auth or make_auth_deps(holder)
    admin_dep = [Depends(active_auth.require_admin)]
    user_dep = [Depends(active_auth.require_non_embed_user)]
    router = APIRouter(prefix="/api/v1", tags=["governance"])

    @router.get("/semantic/yaml", dependencies=admin_dep)
    def get_semantic_yaml() -> dict[str, str]:
        return {
            "domain": holder.domain.domain,
            "yaml_text": dump_semantic_domain(holder.domain),
        }

    @router.put("/semantic/yaml", dependencies=admin_dep)
    def update_semantic_yaml(payload: SemanticYamlUpdateRequest) -> dict[str, Any]:
        try:
            parsed = yaml.safe_load(payload.yaml_text)
        except yaml.YAMLError as exc:
            raise HTTPException(status_code=400, detail=f"YAML syntax error: {exc}") from exc
        if not isinstance(parsed, dict):
            raise HTTPException(status_code=400, detail="Semantic YAML root must be a mapping.")
        try:
            next_domain = SemanticDomain.model_validate(parsed)
            normalized_yaml = dump_semantic_domain(next_domain)
        except (ValidationError, Exception) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid semantic model: {exc}") from exc

        holder.domain = next_domain
        holder.store.save_semantic_yaml(next_domain.domain, normalized_yaml, note="YAML 编辑器保存")
        holder.sync_domain_knowledge()
        holder.freshness_cache.invalidate()
        return {"ok": True, "domain": next_domain.domain, "yaml_text": normalized_yaml}

    @router.get("/semantic/versions", dependencies=admin_dep)
    def list_semantic_versions(limit: int = 20) -> list[dict[str, Any]]:
        return holder.store.list_semantic_versions(domain=holder.domain.domain, limit=limit)

    @router.post("/semantic/versions/{version_id}/rollback", dependencies=admin_dep)
    def rollback_semantic_version(version_id: int) -> dict[str, Any]:
        ver = holder.store.get_semantic_version(version_id)
        if ver is None:
            raise HTTPException(status_code=404, detail=f"未找到语义版本 #{version_id}")
        parsed = yaml.safe_load(str(ver["yaml_text"]))
        next_domain = SemanticDomain.model_validate(parsed)
        normalized_yaml = dump_semantic_domain(next_domain)
        holder.domain = next_domain
        holder.store.save_semantic_yaml(
            next_domain.domain, normalized_yaml, note=f"回滚至版本 #{version_id}"
        )
        holder.sync_domain_knowledge()
        holder.freshness_cache.invalidate()
        return {"ok": True, "domain": next_domain.domain, "yaml_text": normalized_yaml}

    @router.get("/feedback", dependencies=admin_dep)
    def list_feedback(status: str | None = None) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in holder.store.list_feedback(status=status)]

    @router.post("/feedback", dependencies=user_dep)
    def submit_feedback(payload: FeedbackCreateRequest) -> dict[str, Any]:
        item = holder.store.add_feedback(
            session_id=payload.session_id,
            question=payload.question,
            sql=payload.sql,
            contract=payload.contract,
            note=payload.note,
        )
        return item.model_dump(mode="json")

    @router.post("/feedback/{item_id}/promote", dependencies=admin_dep)
    def promote_feedback(
        item_id: int, payload: PromoteFeedbackRequest | None = None
    ) -> dict[str, Any]:
        try:
            item = holder.store.get_feedback(item_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        chosen_contract = (payload.contract if payload else None) or item.contract
        if chosen_contract is None:
            raise HTTPException(
                status_code=400,
                detail="Cannot promote feedback without a valid QueryContract.",
            )
        note = (payload.note if payload and payload.note else "") or item.note
        example = GoldenExample(question=item.question, contract=chosen_contract, note=note)
        holder.append_golden_example(example)
        updated = holder.store.update_feedback_status(item_id, "approved")
        return {
            "ok": True,
            "item": updated.model_dump(mode="json"),
            "golden_example_count": len(holder.orchestrator.knowledge.golden_examples),
        }

    @router.post("/feedback/{item_id}/dismiss", dependencies=admin_dep)
    def dismiss_feedback(item_id: int) -> dict[str, Any]:
        try:
            updated = holder.store.update_feedback_status(item_id, "dismissed")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return updated.model_dump(mode="json")

    @router.get("/trusted-assets", dependencies=user_dep)
    def list_trusted_assets() -> list[dict[str, Any]]:
        return [
            asset.model_dump(mode="json")
            for asset in holder.orchestrator.knowledge.trusted_assets
        ]

    @router.get("/models", dependencies=user_dep)
    def list_models() -> dict[str, Any]:
        return {
            "mode": holder.llm_mode,
            "active_model": holder.active_model,
            "models": holder.available_models,
            "dialect": holder.adapter.dialect,
            "datasource": holder.datasource_label,
            "auth_mode": holder.auth_mode,
        }

    @router.post("/models/active", dependencies=admin_dep)
    def set_active_model(payload: SwitchModelRequest) -> dict[str, Any]:
        try:
            holder.switch_active_model(payload.model)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "mode": holder.llm_mode,
            "active_model": holder.active_model,
            "models": holder.available_models,
            "dialect": holder.adapter.dialect,
            "datasource": holder.datasource_label,
            "auth_mode": holder.auth_mode,
        }

    @router.get("/debug/traces", dependencies=admin_dep)
    def list_debug_traces(limit: int = 30, only_errors: bool = False) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 100))
        return [
            item.model_dump(mode="json")
            for item in holder.trace_recorder.list_recent(limit=safe_limit, only_errors=only_errors)
        ]

    @router.get("/audit/logs", dependencies=admin_dep)
    def list_audit_logs(
        limit: int = 100,
        action: str | None = None,
        status: str | None = None,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        list_fn = getattr(holder.audit_store, "list_events", None)
        if not callable(list_fn):
            return []
        return [
            item.model_dump(mode="json")
            for item in list_fn(limit=limit, action=action or None, status=status or None, user_id=user_id or None)
        ]

    @router.get("/audit/export", dependencies=admin_dep)
    def export_audit_logs(limit: int = 500) -> Response:
        list_fn = getattr(holder.audit_store, "list_events", None)
        events = list_fn(limit=limit) if callable(list_fn) else []
        cols = [
            "timestamp", "user_id", "roles", "action", "dataset",
            "track", "row_count", "status", "duration_ms", "row_policies", "snapshot_hash",
        ]
        rows = [e.model_dump(mode="json") for e in events]
        blob = build_xlsx_workbook_bytes(cols, rows, title="Noema Audit Logs")
        return Response(
            content=blob,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="noema_audit_logs.xlsx"'},
        )

    return router
