"""In-memory runtime log buffer, HTTP request logger middleware, and /api/v1/system/logs route."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Request

from noema.api.auth_deps import AuthDeps

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


class RuntimeLogBuffer(logging.Handler):
    """Thread-safe bounded ring buffer capturing INFO+ records from `noema.*` loggers."""

    def __init__(self, maxlen: int = 200) -> None:
        super().__init__(level=logging.INFO)
        self._entries: deque[dict[str, str]] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        ts = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001
            msg = str(record.msg)
        entry = {
            "ts": ts,
            "level": record.levelname,
            "logger": record.name,
            "message": msg,
        }
        with self._lock:
            self._entries.append(entry)

    def snapshot(self, limit: int = 100) -> list[dict[str, str]]:
        with self._lock:
            items = list(self._entries)
        return list(reversed(items))[: max(1, min(limit, 200))]


def install_runtime_logging(app: FastAPI, auth: AuthDeps | None = None) -> RuntimeLogBuffer:
    """Attach terminal/buffer logging, API request tracing, and `/api/v1/system/logs`."""
    noema_logger = logging.getLogger("noema")
    noema_logger.setLevel(logging.INFO)
    for old in [h for h in noema_logger.handlers if isinstance(h, RuntimeLogBuffer)]:
        noema_logger.removeHandler(old)
    buf = RuntimeLogBuffer(maxlen=200)
    noema_logger.addHandler(buf)

    root_has_handler = bool(logging.getLogger().handlers)
    has_stream = any(type(h) is logging.StreamHandler for h in noema_logger.handlers)
    if not root_has_handler and not has_stream:
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(logging.INFO)
        stream_handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        noema_logger.addHandler(stream_handler)

    http_logger = logging.getLogger("noema.http")

    @app.middleware("http")
    async def log_api_requests(request: Request, call_next: Any) -> Any:
        path = request.url.path
        if not path.startswith("/api/v1/") or path == "/api/v1/system/logs":
            return await call_next(request)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            cost_ms = int((time.perf_counter() - started) * 1000)
            user_ctx = getattr(request.state, "user_context", None)
            role = ",".join(user_ctx.roles) if user_ctx is not None else "anonymous"
            uid = user_ctx.user_id if user_ctx is not None else "anonymous"
            http_logger.warning(
                "[HTTP] %s %s user=%s role=%s status=500 %dms",
                request.method,
                path,
                uid,
                role,
                cost_ms,
            )
            raise
        cost_ms = int((time.perf_counter() - started) * 1000)
        user_ctx = getattr(request.state, "user_context", None)
        role = ",".join(user_ctx.roles) if user_ctx is not None else "anonymous"
        uid = user_ctx.user_id if user_ctx is not None else "anonymous"
        http_logger.info(
            "[HTTP] %s %s user=%s role=%s status=%s %dms",
            request.method,
            path,
            uid,
            role,
            response.status_code,
            cost_ms,
        )
        return response

    logs_deps = [Depends(auth.require_admin)] if auth is not None else []

    @app.get("/api/v1/system/logs", dependencies=logs_deps)
    def get_system_logs(limit: int = 100) -> list[dict[str, str]]:
        return buf.snapshot(limit=limit)

    return buf
