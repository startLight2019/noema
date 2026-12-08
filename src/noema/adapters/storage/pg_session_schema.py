"""SQLAlchemy schema and row mappers for PostgresSessionStore (with workspace_id)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Column, Index, Integer, MetaData, Table, Text

from noema.adapters.storage.session_store import StoredTurnRecord
from noema.core.models import CompiledQuery, QueryContract

SESSION_METADATA = MetaData()

chat_sessions_table = Table(
    "chat_sessions",
    SESSION_METADATA,
    Column("id", Text, primary_key=True),
    Column("workspace_id", Text, nullable=False, server_default="default"),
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
    "ix_chat_turns_ws_session_id",
    chat_turns_table.c.workspace_id,
    chat_turns_table.c.session_id,
    chat_turns_table.c.id,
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
