"""SQLAlchemy schema and row mappers for PostgresSessionStore (with workspace_id)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Column, Index, Integer, MetaData, Table, Text, inspect, text

from noema.adapters.storage.session_store import SessionSummary, StoredTurnRecord
from noema.core.models import CompiledQuery, QueryContract

SESSION_METADATA = MetaData()

chat_sessions_table = Table(
    "chat_sessions",
    SESSION_METADATA,
    Column("id", Text, primary_key=True),
    Column("workspace_id", Text, nullable=False, server_default="default"),
    Column("owner_user_id", Text, nullable=False, server_default="dev_user"),
    Column("title", Text, nullable=False),
    Column("is_pinned", Integer, nullable=False, server_default="0"),
    Column("state_json", Text, nullable=False),
    Column("updated_at", Text, nullable=False),
)

chat_turns_table = Table(
    "chat_turns",
    SESSION_METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("workspace_id", Text, nullable=False, server_default="default"),
    Column("session_id", Text, nullable=False),
    Column("question", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("summary", Text, nullable=False),
    Column("contract_json", Text, nullable=True),
    Column("compiled_json", Text, nullable=True),
    Column("columns_json", Text, nullable=False),
    Column("rows_json", Text, nullable=False),
    Column("snapshot_hash", Text, nullable=False),
    Column("created_at", Text, nullable=False),
)

Index(
    "ix_chat_sessions_ws_pin_updated",
    chat_sessions_table.c.workspace_id,
    chat_sessions_table.c.is_pinned,
    chat_sessions_table.c.updated_at,
)
Index(
    "ix_chat_sessions_ws_owner",
    chat_sessions_table.c.workspace_id,
    chat_sessions_table.c.owner_user_id,
)
Index(
    "ix_chat_turns_ws_session_id",
    chat_turns_table.c.workspace_id,
    chat_turns_table.c.session_id,
    chat_turns_table.c.id,
)


def ensure_pg_session_owner_column(engine: Any) -> None:
    """Idempotently add owner_user_id column and index on existing session tables."""
    cols = {c["name"] for c in inspect(engine).get_columns("chat_sessions")}
    if "owner_user_id" in cols:
        return
    with engine.begin() as conn:
        conn.execute(
            text("ALTER TABLE chat_sessions ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT 'dev_user'")
        )


def session_scope(ws: str, owner_user_id: str | None) -> list[Any]:
    """Return workspace + optional owner filter clauses for chat_sessions queries."""
    clauses: list[Any] = [chat_sessions_table.c.workspace_id == ws]
    if owner_user_id is not None:
        clauses.append(chat_sessions_table.c.owner_user_id == owner_user_id)
    return clauses


def row_to_session_summary(r: Any, *, turn_count: int | None = None) -> SessionSummary:
    """Convert a SQLAlchemy chat_sessions row mapping into a SessionSummary."""
    return SessionSummary(
        id=str(r["id"]),
        title=str(r["title"]),
        is_pinned=bool(r["is_pinned"]),
        turn_count=int(turn_count if turn_count is not None else (r["turn_count"] or 0)),
        updated_at=str(r["updated_at"]),
        owner_user_id=str(r["owner_user_id"] or "dev_user"),
    )


def row_to_turn_record(r: Any) -> StoredTurnRecord:
    """Convert a SQLAlchemy row mapping into a StoredTurnRecord."""
    return StoredTurnRecord(
        id=int(r["id"]),
        session_id=str(r["session_id"]),
        question=str(r["question"]),
        source=str(r["source"]),
        summary=str(r["summary"]),
        contract=QueryContract.model_validate_json(r["contract_json"])
        if r["contract_json"]
        else None,
        compiled=CompiledQuery.model_validate_json(r["compiled_json"])
        if r["compiled_json"]
        else None,
        columns=json.loads(str(r["columns_json"])),
        rows=json.loads(str(r["rows_json"])),
        snapshot_hash=str(r["snapshot_hash"]),
        created_at=str(r["created_at"]),
    )
