"""API routes for listing, testing, saving, and deleting UI-configured LLM profiles."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from noema.adapters.net_guard import validate_outbound_url
from noema.agent.llm import LlmGatewayError, OpenAICompatibleClient
from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder

logger = logging.getLogger("noema.models")


class LlmConfigSaveRequest(BaseModel):
    """Create or update a UI-configured OpenAI-compatible LLM provider/model."""

    name: str = ""
    base_url: str = Field(min_length=1)
    api_key: str = Field(min_length=1)
    model: str = Field(min_length=1)
    activate: bool = True
    test_connection: bool = True


def _probe_openai_endpoint(base_url: str, api_key: str, model: str) -> None:
    client = OpenAICompatibleClient(
        base_url=base_url.strip().rstrip("/"),
        api_key=api_key.strip(),
        model=model.strip(),
        timeout_seconds=15.0,
        max_transport_retries=0,
    )
    try:
        client.complete_json("Reply with JSON.", '{"ok":true}')
    except LlmGatewayError as exc:
        if exc.category == "llm_parse_error":
            return
        raise HTTPException(status_code=400, detail=f"模型连通性测试失败：{exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"模型连通性测试失败：{exc}") from exc


def build_models_router(
    holder: RuntimeHolder, auth: AuthDeps | None = None
) -> APIRouter:
    """Create APIRouter for managing UI-configured LLM providers alongside .env configs."""
    active_auth = auth or make_auth_deps(holder)
    router = APIRouter(
        prefix="/api/v1/models",
        tags=["models"],
        dependencies=[Depends(active_auth.require_admin)],
    )

    @router.get("/configs")
    def list_model_configs() -> dict[str, Any]:
        return {
            "mode": holder.llm_mode,
            "active_model": holder.active_model,
            "models": holder.available_models,
            "configs": holder.list_llm_configs(),
        }

    @router.post("/configs")
    def save_model_config(payload: LlmConfigSaveRequest) -> dict[str, Any]:
        base_url = payload.base_url.strip().rstrip("/")
        api_key = payload.api_key.strip()
        model = payload.model.strip()
        try:
            base_url = validate_outbound_url(base_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if payload.test_connection:
            _probe_openai_endpoint(base_url, api_key, model)

        overridden_by_env = model in holder.env_llm_configs
        summary = holder.llm_store.save_profile(
            name=payload.name.strip() or model,
            base_url=base_url,
            api_key=api_key,
            model=model,
            activate=payload.activate and not overridden_by_env,
        )
        holder.sync_llm_runtime(
            preferred_model=model if (payload.activate and not overridden_by_env) else None
        )
        logger.info(
            "[MODELS] 已保存界面模型配置 model=%s base_url=%s activate=%s overridden_by_env=%s",
            model,
            base_url,
            payload.activate,
            overridden_by_env,
        )
        return {
            "ok": True,
            "overridden_by_env": overridden_by_env,
            "saved": summary.model_dump(mode="json"),
            "mode": holder.llm_mode,
            "active_model": holder.active_model,
            "models": holder.available_models,
            "configs": holder.list_llm_configs(),
        }

    @router.delete("/configs/{profile_id}")
    def delete_model_config(profile_id: str) -> dict[str, Any]:
        if profile_id.startswith("env:"):
            raise HTTPException(status_code=400, detail="配置文件（.env）定义的模型不可在界面删除。")
        if not holder.llm_store.delete_profile(profile_id):
            raise HTTPException(status_code=404, detail=f"未找到模型配置 {profile_id!r}")
        holder.sync_llm_runtime()
        logger.info("[MODELS] 已删除界面模型配置 id=%s active_model=%s", profile_id, holder.active_model)
        return {
            "ok": True,
            "mode": holder.llm_mode,
            "active_model": holder.active_model,
            "models": holder.available_models,
            "configs": holder.list_llm_configs(),
        }

    return router
