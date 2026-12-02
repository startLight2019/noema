"""SQLite store for multi-session conversation history and SessionQueryState recovery."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import Field

from noema.agent.schemas import TurnResult
from noema.core.models import CompiledQuery, FrozenModel, QueryContract
from noema.core.state import SessionQueryState


class SessionSummary(FrozenModel):
    """Lightweight metadata for one persisted conversation session."""

    id: str
    title: str
    is_pinned: bool
    turn_count: int
    updated_at: str


class StoredTurnRecord(FrozenModel):
    """Persisted turn snapshot restoring chart, SQL, and pill state."""

    id: int
    session_id: str
    question: str
    source: str
    summary: str
    contract: QueryContract | None = None
    compiled: CompiledQuery | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    snapshot_hash: str = ""
    created_at: str


class SqliteSessionStore:
    """Persist chat sessions, turn results, and SessionQueryState across restarts."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                is_pinned INTEGER NOT NULL DEFAULT 0,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chat_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                question TEXT NOT NULL,
                source TEXT NOT NULL,
                summary TEXT NOT NULL,
                contract_json TEXT,
                compiled_json TEXT,
                columns_json TEXT NOT NULL,
                rows_json TEXT NOT NULL,
                snapshot_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def save_turn(self, session_id: str, question: str, turn: TurnResult) -> None:
        now = datetime.now(UTC).isoformat()
        existing = self._conn.execute(
            "SELECT title FROM chat_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        title = str(existing["title"]) if existing else question.strip()[:42] or "新对话"
        state_json = turn.state.model_dump_json()
        self._conn.execute(
            """
            INSERT INTO chat_sessions (id, title, is_pinned, state_json, updated_at)
            VALUES (?, ?, 0, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                state_json = excluded.state_json,
                updated_at = excluded.updated_at
            """,
            (session_id, title, state_json, now),
        )
        contract_json = turn.state.last_contract.model_dump_json() if turn.state.last_contract else None
        compiled_json = turn.execution.compiled.model_dump_json() if turn.execution else None
        cols = turn.execution.columns if turn.execution else ()
        rows = turn.execution.rows[:500] if turn.execution else ()
        snap = turn.execution.snapshot_hash if turn.execution else ""
        self._conn.execute(
            """
            INSERT INTO chat_turns (
                session_id, question, source, summary, contract_json, compiled_json,
                columns_json, rows_json, snapshot_hash, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                question,
                turn.source,
                turn.summary,
                contract_json,
                compiled_json,
                json.dumps(list(cols), ensure_ascii=False),
                json.dumps(list(rows), ensure_ascii=False, default=str),
                snap,
                now,
            ),
        )
        self._conn.commit()

    def update_session_state(self, session_id: str, state: SessionQueryState) -> None:
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "UPDATE chat_sessions SET state_json = ?, updated_at = ? WHERE id = ?",
            (state.model_dump_json(), now, session_id),
        )
        self._conn.commit()

    def list_sessions(self, limit: int = 50) -> list[SessionSummary]:
        rows = self._conn.execute(
            """
            SELECT s.id, s.title, s.is_pinned, s.updated_at,
                   (SELECT COUNT(*) FROM chat_turns t WHERE t.session_id = s.id) AS turn_count
            FROM chat_sessions s
            ORDER BY s.is_pinned DESC, s.updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            SessionSummary(
                id=str(r["id"]),
                title=str(r["title"]),
                is_pinned=bool(r["is_pinned"]),
                turn_count=int(r["turn_count"]),
                updated_at=str(r["updated_at"]),
            )
            for r in rows
        ]

    def get_session_detail(
        self, session_id: str
    ) -> tuple[SessionSummary, SessionQueryState | None, list[StoredTurnRecord]] | None:
        s_row = self._conn.execute(
            "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not s_row:
            return None
        t_rows = self._conn.execute(
            "SELECT * FROM chat_turns WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
        turns = [
            StoredTurnRecord(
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
                columns=json.loads(r["columns_json"]),
                rows=json.loads(r["rows_json"]),
                snapshot_hash=str(r["snapshot_hash"]),
                created_at=str(r["created_at"]),
            )
            for r in t_rows
        ]
        state = SessionQueryState.model_validate_json(s_row["state_json"])
        summary = SessionSummary(
            id=str(s_row["id"]),
            title=str(s_row["title"]),
            is_pinned=bool(s_row["is_pinned"]),
            turn_count=len(turns),
            updated_at=str(s_row["updated_at"]),
        )
        return summary, state, turns

    def update_session(
        self, session_id: str, *, title: str | None = None, is_pinned: bool | None = None
    ) -> SessionSummary | None:
        row = self._conn.execute(
            "SELECT title, is_pinned FROM chat_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not row:
            return None
        next_title = title.strip()[:60] if title and title.strip() else str(row["title"])
        next_pin = int(is_pinned) if is_pinned is not None else int(row["is_pinned"])
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "UPDATE chat_sessions SET title = ?, is_pinned = ?, updated_at = ? WHERE id = ?",
            (next_title, next_pin, now, session_id),
        )
        self._conn.commit()
        detail = self.get_session_detail(session_id)
        return detail[0] if detail else None

    def delete_session(self, session_id: str) -> bool:
        self._conn.execute("DELETE FROM chat_turns WHERE session_id = ?", (session_id,))
        cur = self._conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
        self._conn.commit()
        return cur.rowcount > 0
