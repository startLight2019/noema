"""Studio helper routes: database enumeration and AI-assisted full-DB relation discovery."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from noema.adapters.datasources import SqlAlchemyDatasourceAdapter
from noema.adapters.datasources.sql_adapter import list_server_databases
from noema.agent.relation_analyzer import analyze_table_relations
from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder
from noema.core.models import Dialect
from noema.core.profiler import TableSchema

logger = logging.getLogger("noema.studio")


class DatabaseDiscoverRequest(BaseModel):
    """Server-level credentials used to enumerate accessible databases without a DB name."""

    dialect: Dialect
    host: str = Field(min_length=1)
    port: int | None = None
    username: str = Field(min_length=1)
    password: str = ""


class RelationAnalyzeRequest(BaseModel):
    """Inspect selected or all tables in the target datasource to infer JOIN relationships."""

    tables: list[str] = Field(default_factory=list)
    datasource_url: str = ""
    schema_name: str | None = None
    verify_overlap: bool = True


def resolve_dialect_and_label(ds_url: str) -> tuple[Dialect, str]:
    parsed = urlparse(ds_url)
    proto = parsed.scheme.split("+", 1)[0]
    dialect: Dialect = "mysql" if proto.startswith("mysql") else "postgres"
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.path.lstrip("/") or "default"
    return dialect, f"{proto} · {host}{port}/{db_name}"


def _resolve_dialect(ds_url: str) -> Dialect:
    return resolve_dialect_and_label(ds_url)[0]


def _loopback_hint(host: str) -> str:
    """Docker 容器内 localhost/127.0.0.1 指向容器自身，宿主机数据库需走 host.docker.internal。"""
    if host in {"localhost", "127.0.0.1", "::1"}:
        return "。若 Noema 运行在 Docker 容器内，localhost 指向容器自身，连接宿主机数据库请把主机地址改为 host.docker.internal"
    return ""


def activate_datasource_url(
    holder: RuntimeHolder,
    raw_url: str,
    *,
    name: str = "",
    schema_name: str | None = None,
) -> tuple[Dialect, str, list[str], dict[str, Any]]:
    """Test, encrypt-save, and hot-swap holder.adapter to raw_url."""
    dialect, label = resolve_dialect_and_label(raw_url)
    next_adapter = SqlAlchemyDatasourceAdapter(raw_url, dialect=dialect)
    try:
        tables = next_adapter.list_tables(schema=schema_name)
    except Exception as exc:
        next_adapter.dispose()
        host = urlparse(raw_url).hostname or ""
        raise HTTPException(
            status_code=400, detail=f"连接数据源失败：{exc}{_loopback_hint(host)}"
        ) from exc

    if holder.workspace_mode == "demo" and holder.workspace_manager is not None:
        holder.workspace_manager.disable_demo()

    profile = holder.datasource_store.save_and_activate(
        raw_url, name=name, dialect=dialect, label=label
    )
    dispose_fn = getattr(holder.adapter, "dispose", None)
    holder.adapter, holder.datasource_label = next_adapter, label
    holder.freshness_cache.invalidate()
    if callable(dispose_fn):
        dispose_fn()
    logger.info("[STUDIO] 已切换活跃数据源 datasource=%s dialect=%s tables=%d", label, dialect, len(tables))
    return dialect, label, tables, profile.model_dump(mode="json")


def build_studio_db_router(
    holder: RuntimeHolder, auth: AuthDeps | None = None
) -> APIRouter:
    """Create APIRouter exposing database enumeration and table relation analysis."""
    active_auth = auth or make_auth_deps(holder)
    router = APIRouter(
        prefix="/api/v1/studio",
        tags=["studio"],
        dependencies=[Depends(active_auth.require_admin)],
    )

    @router.post("/datasource/databases")
    def discover_databases(payload: DatabaseDiscoverRequest) -> dict[str, Any]:
        host = payload.host.strip()
        username = payload.username.strip()
        port = payload.port or (3306 if payload.dialect == "mysql" else 5432)
        try:
            dbs = list_server_databases(
                dialect=payload.dialect,
                host=host,
                port=port,
                username=username,
                password=payload.password,
            )
        except Exception as exc:
            logger.warning("[STUDIO] 数据库列表探测失败 dialect=%s host=%s:%s err=%s", payload.dialect, host, port, exc)
            raise HTTPException(
                status_code=400, detail=f"连接数据库服务器失败：{exc}{_loopback_hint(host)}"
            ) from exc

        logger.info("[STUDIO] 探测数据库列表 dialect=%s host=%s:%s found=%d", payload.dialect, host, port, len(dbs))
        return {"dialect": payload.dialect, "host": host, "port": port, "databases": dbs}

    @router.post("/relations/analyze")
    def analyze_relations(payload: RelationAnalyzeRequest) -> dict[str, Any]:
        raw_url = payload.datasource_url.strip()
        temp_adapter: SqlAlchemyDatasourceAdapter | None = None
        adapter: Any = holder.adapter
        if raw_url:
            temp_adapter = SqlAlchemyDatasourceAdapter(raw_url, dialect=_resolve_dialect(raw_url))
            adapter = temp_adapter

        list_fn = getattr(adapter, "list_tables", None)
        inspect_fn = getattr(adapter, "inspect_table", None)
        if not callable(list_fn) or not callable(inspect_fn):
            raise HTTPException(status_code=400, detail="当前尚未连接真实业务数据库，请先填写并测试数据库连接。")

        try:
            target_names = [t.strip() for t in payload.tables if t.strip()][:60]
            if not target_names:
                target_names = list(list_fn(schema=payload.schema_name))[:60]
            schemas: list[TableSchema] = []
            for tbl_name in target_names:
                try:
                    schemas.append(inspect_fn(tbl_name, schema=payload.schema_name))
                except Exception as exc:  # noqa: BLE001 - continue analyzing remaining tables
                    logger.debug("跳过无法读取的表 %s: %s", tbl_name, exc)
            if not schemas:
                raise HTTPException(status_code=400, detail="未找到可供分析的数据表。")
            result = analyze_table_relations(
                llm=holder.orchestrator.llm,
                tables=schemas,
                adapter=adapter,
                verify_overlap=payload.verify_overlap,
            )
            logger.info(
                "[STUDIO] 表关联分析 tables=%d found=%d used_llm=%s duration=%dms",
                result["analyzed_table_count"],
                len(result["relations"]),
                result["used_llm"],
                result["duration_ms"],
            )
            return result
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"表关联分析失败：{exc}") from exc
        finally:
            if temp_adapter is not None:
                temp_adapter.dispose()

    return router
