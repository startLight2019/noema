"""SQLite-backed governance storage for feedback queue, promoted examples, and semantic YAML."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from noema.adapters.storage.sqlite_base import SqliteStoreBase, synchronized
from noema.core.models import FrozenModel, QueryContract
from noema.core.trusted_assets import GoldenExample


class FeedbackItem(FrozenModel):
    """User feedback entry queued for admin review and golden-example promotion."""

    id: int
    session_id: str
    question: str
    sql: str = ""
    contract: QueryContract | None = None
    note: str = ""
    status: Literal["pending", "approved", "dismissed"] = "pending"
    created_at: str


class SqliteGovernanceStore(SqliteStoreBase):
    """Zero-dependency SQLite store persisting governance workflow artifacts."""

    def __init__(self, db_path: str = ":memory:") -> None:
        super().__init__(db_path)
        self._init_schema()

    @synchronized
    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS feedback_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                question TEXT NOT NULL,
                sql TEXT NOT NULL DEFAULT '',
                contract_json TEXT,
                note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS promoted_examples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                contract_json TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS semantic_overrides (
                domain TEXT PRIMARY KEY,
                yaml_text TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS glossary_overrides (
                domain TEXT PRIMARY KEY,
                markdown_text TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS semantic_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                domain TEXT NOT NULL,
                yaml_text TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    @synchronized
    def add_feedback(
        self,
        *,
        session_id: str,
        question: str,
        sql: str = "",
        contract: QueryContract | None = None,
        note: str = "",
    ) -> FeedbackItem:
        now = datetime.now(UTC).isoformat()
        contract_json = contract.model_dump_json() if contract is not None else None
        cur = self._conn.execute(
            """
            INSERT INTO feedback_queue
                (session_id, question, sql, contract_json, note, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (session_id, question, sql, contract_json, note, now),
        )
        self._conn.commit()
        return self.get_feedback(int(cur.lastrowid))  # type: ignore[arg-type]

    @synchronized
    def get_feedback(self, item_id: int) -> FeedbackItem:
        row = self._conn.execute(
            "SELECT * FROM feedback_queue WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Feedback item {item_id} not found.")
        return self._row_to_feedback(row)

    @synchronized
    def list_feedback(self, status: str | None = None) -> list[FeedbackItem]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM feedback_queue WHERE status = ? ORDER BY id DESC",
                (status,),
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM feedback_queue ORDER BY id DESC").fetchall()
        return [self._row_to_feedback(row) for row in rows]

    @synchronized
    def update_feedback_status(
        self, item_id: int, status: Literal["pending", "approved", "dismissed"]
    ) -> FeedbackItem:
        cur = self._conn.execute(
            "UPDATE feedback_queue SET status = ? WHERE id = ?",
            (status, item_id),
        )
        self._conn.commit()
        if cur.rowcount == 0:
            raise KeyError(f"Feedback item {item_id} not found.")
        return self.get_feedback(item_id)

    @synchronized
    def save_promoted_example(self, example: GoldenExample) -> None:
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            """
            INSERT INTO promoted_examples (question, contract_json, note, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (example.question, example.contract.model_dump_json(), example.note, now),
        )
        self._conn.commit()

    @synchronized
    def list_promoted_examples(self) -> list[GoldenExample]:
        rows = self._conn.execute("SELECT * FROM promoted_examples ORDER BY id ASC").fetchall()
        return [
            GoldenExample(
                question=row["question"],
                contract=QueryContract.model_validate(json.loads(row["contract_json"])),
                note=row["note"],
            )
            for row in rows
        ]

    @synchronized
    def save_semantic_yaml(self, domain: str, yaml_text: str, note: str = "更新语义模型") -> None:
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            """
            INSERT INTO semantic_overrides (domain, yaml_text, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(domain) DO UPDATE SET
                yaml_text = excluded.yaml_text,
                updated_at = excluded.updated_at
            """,
            (domain, yaml_text, now),
        )
        latest = self._conn.execute(
            "SELECT yaml_text FROM semantic_versions WHERE domain = ? ORDER BY id DESC LIMIT 1",
            (domain,),
        ).fetchone()
        if latest is None or str(latest["yaml_text"]) != yaml_text:
            self._conn.execute(
                "INSERT INTO semantic_versions (domain, yaml_text, note, created_at) VALUES (?, ?, ?, ?)",
                (domain, yaml_text, note, now),
            )
        self._conn.commit()

    @synchronized
    def list_semantic_versions(self, domain: str | None = None, limit: int = 20) -> list[dict[str, object]]:
        if domain:
            rows = self._conn.execute(
                "SELECT id, domain, note, created_at FROM semantic_versions WHERE domain = ? ORDER BY id DESC LIMIT ?",
                (domain, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT id, domain, note, created_at FROM semantic_versions ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {"id": int(r["id"]), "domain": str(r["domain"]), "note": str(r["note"]), "created_at": str(r["created_at"])}
            for r in rows
        ]

    @synchronized
    def get_semantic_version(self, version_id: int) -> dict[str, object] | None:
        row = self._conn.execute(
            "SELECT id, domain, yaml_text, note, created_at FROM semantic_versions WHERE id = ?",
            (version_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": int(row["id"]),
            "domain": str(row["domain"]),
            "yaml_text": str(row["yaml_text"]),
            "note": str(row["note"]),
            "created_at": str(row["created_at"]),
        }

    @synchronized
    def load_semantic_yaml(self, domain: str) -> str | None:
        row = self._conn.execute(
            "SELECT yaml_text FROM semantic_overrides WHERE domain = ?",
            (domain,),
        ).fetchone()
        return str(row["yaml_text"]) if row is not None else None

    @synchronized
    def load_latest_semantic_yaml(self) -> tuple[str, str] | None:
        row = self._conn.execute(
            "SELECT domain, yaml_text FROM semantic_overrides ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return str(row["domain"]), str(row["yaml_text"])

    @synchronized
    def save_glossary(self, domain: str, markdown_text: str) -> None:
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            """
            INSERT INTO glossary_overrides (domain, markdown_text, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(domain) DO UPDATE SET
                markdown_text = excluded.markdown_text,
                updated_at = excluded.updated_at
            """,
            (domain, markdown_text, now),
        )
        self._conn.commit()

    @synchronized
    def load_glossary(self, domain: str) -> str | None:
        row = self._conn.execute(
            "SELECT markdown_text FROM glossary_overrides WHERE domain = ?",
            (domain,),
        ).fetchone()
        return str(row["markdown_text"]) if row is not None else None

    @staticmethod
    def _row_to_feedback(row: sqlite3.Row) -> FeedbackItem:
        raw_contract = row["contract_json"]
        contract = (
            QueryContract.model_validate(json.loads(raw_contract)) if raw_contract else None
        )
        return FeedbackItem(
            id=int(row["id"]),
            session_id=str(row["session_id"]),
            question=str(row["question"]),
            sql=str(row["sql"]),
            contract=contract,
            note=str(row["note"]),
            status=row["status"],
            created_at=str(row["created_at"]),
        )


__all__ = ["FeedbackItem", "Field", "SqliteGovernanceStore"]
