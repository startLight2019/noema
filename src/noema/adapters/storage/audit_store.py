"""Structured SQLite AuditSink recording governed/exploratory queries, exports, and sandbox runs."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from noema.adapters.interfaces import AuditSink
from noema.core.models import FrozenModel


class AuditEventRecord(FrozenModel):
    """Persisted governance audit entry for query, export, and sandbox actions."""

    id: int
    timestamp: str
    user_id: str
    roles: str
    action: str
    dataset: str
    track: str
    sql_text: str
    row_policies: str
    row_count: int
    status: str
    duration_ms: int
    snapshot_hash: str


class SqliteAuditStore(AuditSink):
    """SQLite AuditSink implementation supporting filtering and compliance export."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                user_id TEXT NOT NULL,
                roles TEXT NOT NULL,
                action TEXT NOT NULL,
                dataset TEXT NOT NULL DEFAULT '',
                track TEXT NOT NULL DEFAULT '',
                sql_text TEXT NOT NULL DEFAULT '',
                row_policies TEXT NOT NULL DEFAULT '',
                row_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ok',
                duration_ms INTEGER NOT NULL DEFAULT 0,
                snapshot_hash TEXT NOT NULL DEFAULT ''
            )
            """
        )
        self._conn.commit()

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
        self._conn.execute(
            """
            INSERT INTO audit_events (
                timestamp, user_id, roles, action, dataset, track, sql_text,
                row_policies, row_count, status, duration_ms, snapshot_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(event.get("timestamp") or datetime.now(UTC).isoformat()),
                str(event.get("user_id") or "anonymous"),
                roles_str,
                str(event.get("action") or "query"),
                str(event.get("dataset") or ""),
                str(event.get("track") or ""),
                str(event.get("sql_text") or ""),
                policies_str,
                int(event.get("row_count") or 0),
                str(event.get("status") or "ok"),
                int(event.get("duration_ms") or 0),
                str(event.get("snapshot_hash") or ""),
            ),
        )
        self._conn.commit()

    def list_events(
        self,
        *,
        limit: int = 50,
        action: str | None = None,
        status: str | None = None,
        user_id: str | None = None,
    ) -> list[AuditEventRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if action:
            clauses.append("action = ?")
            params.append(action)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(limit, 500)))
        rows = self._conn.execute(
            f"SELECT * FROM audit_events {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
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
