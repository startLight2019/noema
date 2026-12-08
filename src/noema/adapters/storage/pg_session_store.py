"""PostgreSQL (SQLAlchemy) SessionStore with workspace_id isolation columns & indexes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import create_engine, delete, func, select, update
from sqlalchemy.dialects import postgresql as pg_dialect
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.engine import Engine

from noema.adapters.storage.pg_session_schema import (
    SESSION_METADATA,
    chat_sessions_table,
    chat_turns_table,
    row_to_turn_record,
)
from noema.adapters.storage.session_store import SessionSummary, StoredTurnRecord
from noema.agent.schemas import TurnResult
from noema.core.state import SessionQueryState

_UPSERT_DIALECTS = {
    "postgresql": pg_dialect.insert,
    "sqlite": sqlite_dialect.insert,
}


class PostgresSessionStore:
    """SQLAlchemy-backed SessionStore targeting PostgreSQL (and SQLite in tests)."""

    def __init__(
        self,
        dsn: str = "",
        *,
        engine: Engine | None = None,
        default_workspace_id: str = "default",
    ) -> None:
        if engine is None and not dsn:
            raise ValueError("PostgresSessionStore requires dsn or an existing SQLAlchemy Engine.")
        self._owns_engine = engine is None
        self._engine: Engine = engine or create_engine(dsn, pool_pre_ping=True, future=True)
        self.default_workspace_id = default_workspace_id or "default"
        SESSION_METADATA.create_all(self._engine)

    def dispose(self) -> None:
        if self._owns_engine:
            self._engine.dispose()

    def _ws(self, workspace_id: str | None) -> str:
        return (workspace_id or self.default_workspace_id).strip() or "default"

    def _upsert_session(
        self,
        conn: Any,
        *,
        session_id: str,
        ws: str,
        title: str,
        state_json: str,
        updated_at: str,
    ) -> None:
        values = {
            "id": session_id,
            "workspace_id": ws,
            "title": title,
            "is_pinned": 0,
            "state_json": state_json,
            "updated_at": updated_at,
        }
        insert_fn = _UPSERT_DIALECTS.get(conn.dialect.name)
        if insert_fn is not None:
            stmt = insert_fn(chat_sessions_table).values(**values).on_conflict_do_update(
                index_elements=["id"],
                set_={"state_json": state_json, "updated_at": updated_at},
                where=(chat_sessions_table.c.workspace_id == ws),
            )
            conn.execute(stmt)
            return
        existing = conn.execute(
            select(chat_sessions_table.c.id).where(chat_sessions_table.c.id == session_id)
        ).first()
        if existing:
            conn.execute(
                update(chat_sessions_table)
                .where(chat_sessions_table.c.id == session_id, chat_sessions_table.c.workspace_id == ws)
                .values(state_json=state_json, updated_at=updated_at)
            )
        else:
            conn.execute(chat_sessions_table.insert().values(**values))

    def save_turn(
        self,
        session_id: str,
        question: str,
        turn: TurnResult,
        *,
        workspace_id: str | None = None,
    ) -> None:
        ws = self._ws(workspace_id)
        now = datetime.now(UTC).isoformat()
        cols = turn.execution.columns if turn.execution else ()
        rows = turn.execution.rows[:500] if turn.execution else ()

        with self._engine.begin() as conn:
            existing = conn.execute(
                select(chat_sessions_table.c.title, chat_sessions_table.c.workspace_id).where(
                    chat_sessions_table.c.id == session_id
                )
            ).mappings().first()
            if existing is not None and str(existing["workspace_id"]) != ws:
                raise PermissionError(f"会话 {session_id!r} 不属于当前工作空间。")
            title = str(existing["title"]) if existing else (question.strip()[:42] or "新对话")
            self._upsert_session(
                conn,
                session_id=session_id,
                ws=ws,
                title=title,
                state_json=turn.state.model_dump_json(),
                updated_at=now,
            )
            conn.execute(
                chat_turns_table.insert().values(
                    workspace_id=ws,
                    session_id=session_id,
                    question=question,
                    source=turn.source,
                    summary=turn.summary,
                    contract_json=turn.state.last_contract.model_dump_json()
                    if turn.state.last_contract
                    else None,
                    compiled_json=turn.execution.compiled.model_dump_json()
                    if turn.execution
                    else None,
                    columns_json=json.dumps(list(cols), ensure_ascii=False),
                    rows_json=json.dumps(list(rows), ensure_ascii=False, default=str),
                    snapshot_hash=turn.execution.snapshot_hash if turn.execution else "",
                    created_at=now,
                )
            )

    def update_session_state(
        self, session_id: str, state: SessionQueryState, *, workspace_id: str | None = None
    ) -> None:
        ws = self._ws(workspace_id)
        now = datetime.now(UTC).isoformat()
        with self._engine.begin() as conn:
            conn.execute(
                update(chat_sessions_table)
                .where(chat_sessions_table.c.id == session_id, chat_sessions_table.c.workspace_id == ws)
                .values(state_json=state.model_dump_json(), updated_at=now)
            )

    def list_sessions(
        self, limit: int = 50, *, workspace_id: str | None = None
    ) -> list[SessionSummary]:
        ws = self._ws(workspace_id)
        turn_count_sq = (
            select(func.count(chat_turns_table.c.id))
            .where(
                chat_turns_table.c.session_id == chat_sessions_table.c.id,
                chat_turns_table.c.workspace_id == ws,
            )
            .correlate(chat_sessions_table)
            .scalar_subquery()
        )
        stmt = (
            select(
                chat_sessions_table.c.id,
                chat_sessions_table.c.title,
                chat_sessions_table.c.is_pinned,
                chat_sessions_table.c.updated_at,
                turn_count_sq.label("turn_count"),
            )
            .where(chat_sessions_table.c.workspace_id == ws)
            .order_by(chat_sessions_table.c.is_pinned.desc(), chat_sessions_table.c.updated_at.desc())
            .limit(max(1, min(limit, 500)))
        )
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).mappings().fetchall()
        return [
            SessionSummary(
                id=str(r["id"]),
                title=str(r["title"]),
                is_pinned=bool(r["is_pinned"]),
                turn_count=int(r["turn_count"] or 0),
                updated_at=str(r["updated_at"]),
            )
            for r in rows
        ]

    def get_session_detail(
        self, session_id: str, *, workspace_id: str | None = None
    ) -> tuple[SessionSummary, SessionQueryState | None, list[StoredTurnRecord]] | None:
        ws = self._ws(workspace_id)
        with self._engine.connect() as conn:
            s_row = conn.execute(
                select(chat_sessions_table).where(
                    chat_sessions_table.c.id == session_id,
                    chat_sessions_table.c.workspace_id == ws,
                )
            ).mappings().first()
            if not s_row:
                return None
            t_rows = conn.execute(
                select(chat_turns_table)
                .where(
                    chat_turns_table.c.session_id == session_id,
                    chat_turns_table.c.workspace_id == ws,
                )
                .order_by(chat_turns_table.c.id.asc())
            ).mappings().fetchall()

        turns = [row_to_turn_record(r) for r in t_rows]
        state = SessionQueryState.model_validate_json(str(s_row["state_json"]))
        summary = SessionSummary(
            id=str(s_row["id"]),
            title=str(s_row["title"]),
            is_pinned=bool(s_row["is_pinned"]),
            turn_count=len(turns),
            updated_at=str(s_row["updated_at"]),
        )
        return summary, state, turns

    def update_session(
        self,
        session_id: str,
        *,
        title: str | None = None,
        is_pinned: bool | None = None,
        workspace_id: str | None = None,
    ) -> SessionSummary | None:
        ws = self._ws(workspace_id)
        now = datetime.now(UTC).isoformat()
        with self._engine.begin() as conn:
            row = conn.execute(
                select(chat_sessions_table.c.title, chat_sessions_table.c.is_pinned).where(
                    chat_sessions_table.c.id == session_id,
                    chat_sessions_table.c.workspace_id == ws,
                )
            ).mappings().first()
            if not row:
                return None
            next_title = title.strip()[:60] if title and title.strip() else str(row["title"])
            next_pin = int(is_pinned) if is_pinned is not None else int(row["is_pinned"])
            conn.execute(
                update(chat_sessions_table)
                .where(
                    chat_sessions_table.c.id == session_id,
                    chat_sessions_table.c.workspace_id == ws,
                )
                .values(title=next_title, is_pinned=next_pin, updated_at=now)
            )
        detail = self.get_session_detail(session_id, workspace_id=ws)
        return detail[0] if detail else None

    def delete_session(self, session_id: str, *, workspace_id: str | None = None) -> bool:
        ws = self._ws(workspace_id)
        with self._engine.begin() as conn:
            conn.execute(
                delete(chat_turns_table).where(
                    chat_turns_table.c.session_id == session_id,
                    chat_turns_table.c.workspace_id == ws,
                )
            )
            res = conn.execute(
                delete(chat_sessions_table).where(
                    chat_sessions_table.c.id == session_id,
                    chat_sessions_table.c.workspace_id == ws,
                )
            )
            return bool(res.rowcount and res.rowcount > 0)
