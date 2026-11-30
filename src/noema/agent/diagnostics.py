"""Structured error classification and diagnostic trace recording."""

from __future__ import annotations

import json
import logging
import re
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from noema.agent.llm import LlmGatewayError
from noema.core.errors import ContractValidationError, PermissionDeniedError, UnsafeSqlError
from noema.core.models import FrozenModel

logger = logging.getLogger("noema.trace")

ErrorCategory = Literal[
    "permission_denied",
    "network_error",
    "llm_http_error",
    "validation_error",
    "db_error",
    "unknown_error",
]

_CREDENTIAL_URL_RE = re.compile(r"([a-zA-Z0-9+_-]+://)([^:@/\s]+):([^@/\s]+)@")


def sanitize_sensitive_text(text: str) -> str:
    """Mask inline URL passwords or bearer secrets before logging or returning to UI."""
    return _CREDENTIAL_URL_RE.sub(r"\1\2:***@", text)


class ErrorDetail(FrozenModel):
    """Structured diagnostic payload attached to failed or denied turns."""

    trace_id: str
    category: ErrorCategory
    stage: str
    model: str
    dialect: str
    attempts: int
    summary: str
    raw_error: str
    hint: str
    attempt_errors: tuple[str, ...] = ()
    timestamp: str


class TraceRecord(FrozenModel):
    """Single query turn or direct contract execution trace entry."""

    trace_id: str
    timestamp: str
    session_id: str
    question: str
    status: str
    source: str
    model: str
    dialect: str
    duration_ms: int
    sql: str = ""
    error_detail: ErrorDetail | None = None


def new_trace_id() -> str:
    """Generate a compact traceable ID for a query turn."""
    return f"tr-{uuid4().hex[:10]}"


def classify_error(
    exc: Exception,
    *,
    trace_id: str,
    stage: str,
    model: str,
    dialect: str,
    attempts: int,
    attempt_errors: tuple[str, ...] = (),
) -> ErrorDetail:
    """Classify an execution exception into an actionable Chinese diagnostic detail."""
    raw = sanitize_sensitive_text(f"{type(exc).__name__}: {exc}")
    now = datetime.now(UTC).isoformat()

    if isinstance(exc, PermissionDeniedError):
        category: ErrorCategory = "permission_denied"
        summary = f"权限或安全策略拦截：{exc}"
        hint = "当前账号权限或只读 SQL 护栏限制了该操作；请检查数据集授权、行级策略或切换合规查询。"
    elif isinstance(exc, LlmGatewayError):
        if exc.category == "network_error":
            category = "network_error"
            summary = f"模型网关连接失败（已尝试 {exc.attempts} 次）：{exc.raw_error}"
        elif exc.category == "llm_http_error":
            category = "llm_http_error"
            summary = f"模型网关返回 HTTP {exc.status_code or '异常'}：{exc.raw_error}"
        else:
            category = "validation_error"
            summary = f"模型输出解析失败：{exc.raw_error}"
        hint = sanitize_sensitive_text(exc.hint)
    elif isinstance(exc, OSError):
        category = "network_error"
        summary = f"网络连接异常：{exc}"
        hint = "与下游服务的 TCP 连接被重置或中断，请检查本地网关进程、代理及超时配置。"
    elif isinstance(exc, (ContractValidationError, UnsafeSqlError, ValidationError, ValueError)):
        category = "validation_error"
        summary = f"查询契约或语义校验未通过：{exc}"
        hint = "模型生成的字段或语法未通过语义层/只读校验，建议改用明确指标名或切换模型重试。"
    elif isinstance(exc, SQLAlchemyError) or stage == "db_execute":
        category = "db_error"
        summary = f"数据库执行异常（{dialect}）：{exc}"
        hint = "请检查目标数据库连接串、表结构与语义映射是否一致，或查看服务端日志中的完整 SQL。"
    else:
        category = "unknown_error"
        summary = f"执行发生未预期异常：{exc}"
        hint = "请打开诊断抽屉复制 Trace ID 并结合服务端日志排查。"

    return ErrorDetail(
        trace_id=trace_id,
        category=category,
        stage=stage,
        model=model,
        dialect=dialect,
        attempts=attempts,
        summary=sanitize_sensitive_text(summary),
        raw_error=raw,
        hint=hint,
        attempt_errors=tuple(sanitize_sensitive_text(item) for item in attempt_errors),
        timestamp=now,
    )


class TraceRecorder:
    """In-memory ring buffer + optional JSONL persistence for query diagnostics."""

    def __init__(self, log_path: Path | None = None, *, max_entries: int = 100) -> None:
        self.log_path = log_path
        self._records: deque[TraceRecord] = deque(maxlen=max_entries)
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, entry: TraceRecord) -> None:
        """Append trace record to ring buffer, optional JSONL file, and structured logger."""
        self._records.appendleft(entry)
        if entry.error_detail is not None:
            logger.warning(
                "问数异常 trace=%s category=%s stage=%s model=%s summary=%s",
                entry.trace_id,
                entry.error_detail.category,
                entry.error_detail.stage,
                entry.model,
                entry.error_detail.summary,
            )
        else:
            logger.info(
                "问数完成 trace=%s source=%s model=%s dialect=%s duration_ms=%d",
                entry.trace_id,
                entry.source,
                entry.model,
                entry.dialect,
                entry.duration_ms,
            )
        if self.log_path is not None:
            line = json.dumps(entry.model_dump(mode="json"), ensure_ascii=False)
            with self.log_path.open("a", encoding="utf-8") as fp:
                fp.write(f"{line}\n")

    def list_recent(self, *, limit: int = 30, only_errors: bool = False) -> list[TraceRecord]:
        """Return most recent trace records ordered newest first."""
        items = (r for r in self._records if not only_errors or r.error_detail is not None)
        out: list[TraceRecord] = []
        for item in items:
            out.append(item)
            if len(out) >= limit:
                break
        return out
