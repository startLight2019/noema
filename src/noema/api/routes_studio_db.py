"""Studio helper route: discover databases on a target MySQL/PostgreSQL server."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from noema.adapters.datasources.sql_adapter import list_server_databases
from noema.core.models import Dialect

logger = logging.getLogger("noema.studio")


class DatabaseDiscoverRequest(BaseModel):
    """Server-level credentials used to enumerate accessible databases without a DB name."""

    dialect: Dialect
    host: str = Field(min_length=1)
    port: int | None = None
    username: str = Field(min_length=1)
    password: str = ""


def build_studio_db_router() -> APIRouter:
    """Create APIRouter exposing server-level database enumeration."""
    router = APIRouter(prefix="/api/v1/studio", tags=["studio"])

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
            raise HTTPException(status_code=400, detail=f"连接数据库服务器失败：{exc}") from exc

        logger.info("[STUDIO] 探测数据库列表 dialect=%s host=%s:%s found=%d", payload.dialect, host, port, len(dbs))
        return {"dialect": payload.dialect, "host": host, "port": port, "databases": dbs}

    return router
