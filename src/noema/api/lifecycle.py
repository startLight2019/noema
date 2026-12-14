"""FastAPI lifecycle management (graceful shutdown) and CORS configuration."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

_logger = logging.getLogger("noema.lifecycle")


def parse_cors_origins(raw: str | None = None) -> list[str]:
    """Parse comma-separated NOEMA_CORS_ORIGINS list."""
    val = raw if raw is not None else os.environ.get("NOEMA_CORS_ORIGINS", "")
    return [item.strip() for item in val.split(",") if item.strip()]


def install_cors(app: FastAPI, origins: list[str] | None = None) -> None:
    """Enable CORSMiddleware when NOEMA_CORS_ORIGINS is non-empty."""
    allowed = origins if origins is not None else parse_cors_origins()
    if not allowed:
        return
    allow_creds = "*" not in allowed
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed,
        allow_credentials=allow_creds,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def build_lifespan(holder: Any) -> Any:
    """Create FastAPI lifespan handler stopping PulseScheduler and closing DB stores."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if holder.pulse_scheduler is not None:
                holder.pulse_scheduler.stop()
            for resource_name in (
                "adapter",
                "store",
                "board_store",
                "role_store",
                "datasource_store",
                "llm_store",
                "session_store",
                "audit_store",
            ):
                res = getattr(holder, resource_name, None)
                if res is None:
                    continue
                for method_name in ("close", "dispose"):
                    fn = getattr(res, method_name, None)
                    if callable(fn):
                        try:
                            fn()
                        except Exception as exc:  # noqa: BLE001 - best-effort shutdown cleanup
                            _logger.debug("shutdown cleanup failed for %s: %s", resource_name, exc)
                        break

    return lifespan
