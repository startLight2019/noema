"""PostgreSQL (SQLAlchemy) AuditSink with multi-tenant workspace_id & index reserved."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Column, Index, Integer, MetaData, Table, Text, create_engine, select
from sqlalchemy.engine import Engine

from noema.adapters.interfaces import AuditSink
from noema.adapters.storage.audit_store import AuditEventRecord

_METADATA = MetaData()

audit_events_table = Table(
    "audit_events",
    _METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("workspace_id", Text, nullable=False, server_default="default"),
    Column("timestamp", Text, nullable=False),
    Column("user_id", Text, nullable=False),
    Column("roles", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("dataset", Text, nullable=False, server_default=""),
    Column("track", Text, nullable=False, server_default=""),
    Column("sql_text", Text, nullable=False, server_default=""),
    Column("row_policies", Text, nullable=False, server_default=""),
    Column("row_count", Integer, nullable=False, server_default="0"),
    Column("status", Text, nullable=False, server_default="ok"),
    Column("duration_ms", Integer, nullable=False, server_default="0"),
    Column("snapshot_hash", Text, nullable=False, server_default=""),
)

Index("ix_audit_events_ws_id", audit_events_table.c.workspace_id, audit_events_table.c.id.desc())


class PostgresAuditStore(AuditSink):
    """SQLAlchemy-backed AuditSink targeting PostgreSQL (and SQLite in tests)."""

    def __init__(
        self,
        dsn: str = "",
        *,
        engine: Engine | None = None,
        default_workspace_id: str = "default",
    ) -> None:
        if engine is None and not dsn:
            raise ValueError("PostgresAuditStore requires dsn or an existing SQLAlchemy Engine.")
        self._owns_engine = engine is None
        self._engine: Engine = engine or create_engine(dsn, pool_pre_ping=True, future=True)
        self.default_workspace_id = default_workspace_id or "default"
        _METADATA.create_all(self._engine)

    def dispose(self) -> None:
        if self._owns_engine:
            self._engine.dispose()

    def record(self, event: Mapping[str, Any]) -> None:
        roles_raw = event.get("roles", ())
        roles_str = (
            ", ".join(str(r) for r in roles_raw)
            if isinstance(roles_raw, (list, tuple, set))
            else str(roles_raw or "")
        )
        policies_raw = event.get("row_policies", ())
        policies_str = (
            "; ".join(str(p) for p in policies_raw)
            if isinstance(policies_raw, (list, tuple))
            else str(policies_raw or "")
        )
        ws = str(event.get("workspace_id") or self.default_workspace_id).strip() or "default"
        row = {
            "workspace_id": ws,
            "timestamp": str(event.get("timestamp") or datetime.now(UTC).isoformat()),
            "user_id": str(event.get("user_id") or "anonymous"),
            "roles": roles_str,
            "action": str(event.get("action") or "query"),
            "dataset": str(event.get("dataset") or ""),
            "track": str(event.get("track") or ""),
            "sql_text": str(event.get("sql_text") or ""),
            "row_policies": policies_str,
            "row_count": int(event.get("row_count") or 0),
            "status": str(event.get("status") or "ok"),
            "duration_ms": int(event.get("duration_ms") or 0),
            "snapshot_hash": str(event.get("snapshot_hash") or ""),
        }
        with self._engine.begin() as conn:
            conn.execute(audit_events_table.insert().values(**row))

    def list_events(
        self,
        *,
        limit: int = 50,
        action: str | None = None,
        status: str | None = None,
        user_id: str | None = None,
        workspace_id: str | None = None,
    ) -> list[AuditEventRecord]:
        stmt = select(audit_events_table)
        if workspace_id:
            stmt = stmt.where(audit_events_table.c.workspace_id == workspace_id)
        if action:
            stmt = stmt.where(audit_events_table.c.action == action)
        if status:
            stmt = stmt.where(audit_events_table.c.status == status)
        if user_id:
            stmt = stmt.where(audit_events_table.c.user_id == user_id)
        stmt = stmt.order_by(audit_events_table.c.id.desc()).limit(max(1, min(limit, 500)))
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).mappings().fetchall()
        return [
            AuditEventRecord(
                id=int(r["id"]),
                timestamp=str(r["timestamp"]),
                user_id=str(r["user_id"]),
                roles=str(r["roles"]),
                action=str(r["action"]),
                dataset=str(r["dataset"]),
                track=str(r["track"]),
                sql_text=str(r["sql_text"]),
                row_policies=str(r["row_policies"]),
                row_count=int(r["row_count"]),
                status=str(r["status"]),
                duration_ms=int(r["duration_ms"]),
                snapshot_hash=str(r["snapshot_hash"]),
            )
            for r in rows
        ]
