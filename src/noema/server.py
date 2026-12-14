"""Noema server entrypoint defaulting to a clean workspace with optional isolated demo sandbox."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI

from noema.adapters.auth_jwt import build_runtime_auth
from noema.adapters.storage import SqliteDatasourceStore
from noema.adapters.storage.llm_store import SqliteLlmStore
from noema.adapters.vector_retriever import build_runtime_retriever
from noema.agent import (
    LlmClient,
    NoemaOrchestrator,
    OpenAICompatibleClient,
    RuleBasedDemoLlm,
)
from noema.api import create_app
from noema.demo_presets import SqliteDemoAdapter
from noema.workspace import WorkspaceManager, build_workspace_bundle

__all__ = ["SqliteDemoAdapter", "build_runtime_app", "load_dotenv", "main"]

_ROOT = Path(__file__).resolve().parents[2]


def load_dotenv(env_path: Path) -> None:
    """Load key=value pairs from a local .env file without overriding process env."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and not os.environ.get(key):
            os.environ[key] = value


def _select_llm(
    llm_store: SqliteLlmStore | None = None,
) -> tuple[LlmClient, Literal["llm", "demo"], list[str], str, dict[str, tuple[str, str]]]:
    api_key = os.environ.get("NOEMA_LLM_API_KEY", "").strip()
    base_url = os.environ.get("NOEMA_LLM_BASE_URL", "").strip().rstrip("/")
    raw_models = [m.strip() for m in os.environ.get("NOEMA_LLM_MODELS", "").split(",") if m.strip()]
    default_model = os.environ.get("NOEMA_LLM_MODEL", "").strip() or (raw_models[0] if raw_models else "")
    env_configs: dict[str, tuple[str, str]] = {}
    if api_key and base_url and default_model:
        env_configs = {m: (base_url, api_key) for m in dict.fromkeys([default_model, *raw_models])}
    ui_models = [p.model for p in (llm_store.list_profiles() if llm_store else []) if p.model not in env_configs]
    merged = list(dict.fromkeys([*env_configs.keys(), *ui_models]))
    if env_configs:
        return OpenAICompatibleClient(base_url=base_url, api_key=api_key, model=default_model), "llm", merged, default_model, env_configs
    if llm_store is not None and ui_models:
        try:
            active_ui = llm_store.get_active_secret() or llm_store.get_by_model_secret(ui_models[0])
            if active_ui is not None:
                summary, saved_key = active_ui
                return OpenAICompatibleClient(base_url=summary.base_url, api_key=saved_key, model=summary.model), "llm", merged, summary.model, env_configs
        except ValueError as exc:
            logging.getLogger("noema.server").warning("已忽略损坏的持久化大模型凭证：%s", exc)
    return RuleBasedDemoLlm(), "demo", [], "RuleBasedDemoLlm", env_configs


def build_runtime_app(
    *,
    data_dir: Path | None = None,
    env_path: Path | None = None,
    workspace_mode: Literal["clean", "demo"] | None = None,
) -> FastAPI:
    """Build the runnable Noema FastAPI application (defaults to a clean workspace)."""
    load_dotenv(env_path if env_path is not None else (_ROOT / ".env"))
    active_dir = data_dir or (_ROOT / "data")

    raw_mode = (workspace_mode or os.environ.get("NOEMA_MODE", "clean")).strip().lower()
    resolved_mode: Literal["clean", "demo"] = "demo" if raw_mode == "demo" else "clean"

    retriever = build_runtime_retriever()
    llm_store = SqliteLlmStore(str(active_dir / "noema_llms.db"))
    llm_client, llm_mode, available_models, active_model, env_llm_configs = _select_llm(llm_store)
    datasource_store = SqliteDatasourceStore(str(active_dir / "noema_datasources.db"))

    bundle = build_workspace_bundle(
        resolved_mode,
        data_dir=active_dir,
        datasource_store=datasource_store,
        retriever=retriever,
    )
    orchestrator = NoemaOrchestrator(llm=llm_client, knowledge=bundle.knowledge)
    auth_provider, auth_mode = build_runtime_auth(bundle.role_store)
    manager = WorkspaceManager(data_dir=active_dir, retriever=retriever)

    logging.getLogger("noema.server").info(
        "[BOOT] 加载完成 mode=%s domain=%s datasets=%d datasource=%s(%s) llm=%s(%s) auth=%s persistence=%s",
        bundle.mode,
        bundle.domain.domain,
        len(bundle.domain.datasets),
        bundle.datasource_label or "-",
        bundle.adapter.dialect,
        llm_mode,
        active_model,
        auth_mode,
        bundle.persistence_backend,
    )
    return create_app(
        orchestrator=orchestrator,
        domain=bundle.domain,
        adapter=bundle.adapter,
        auth_provider=auth_provider,
        store=bundle.store,
        board_store=bundle.board_store,
        doc_index=bundle.doc_index,
        llm_mode=llm_mode,
        available_models=available_models,
        active_model=active_model,
        trace_recorder=bundle.trace_recorder,
        datasource_label=bundle.datasource_label,
        role_store=bundle.role_store,
        datasource_store=datasource_store,
        llm_store=llm_store,
        env_llm_configs=env_llm_configs,
        session_store=bundle.session_store,
        audit_store=bundle.audit_store,
        auth_mode=auth_mode,
        workspace_mode=bundle.mode,
        workspace_manager=manager,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    load_dotenv(_ROOT / ".env")
    host = os.environ.get("NOEMA_HOST", "127.0.0.1")
    port = int(os.environ.get("NOEMA_PORT", "8088"))
    app = build_runtime_app()
    holder = app.state.holder
    logging.getLogger("noema.server").info(
        "[BOOT] Noema 启动: url=http://%s:%d mode=%s domain=%s datasource=%s dialect=%s model=%s",
        host,
        port,
        holder.workspace_mode,
        holder.domain.domain,
        holder.datasource_label or "-",
        holder.adapter.dialect,
        holder.active_model,
    )
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
