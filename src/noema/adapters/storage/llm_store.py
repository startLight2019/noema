"""Encrypted SQLite store for UI-configured OpenAI-compatible LLM profiles."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from noema.adapters.storage.crypto import (
    decrypt_secret as _decrypt_secret,
)
from noema.adapters.storage.crypto import (
    derive_master_key as _derive_master_key,
)
from noema.adapters.storage.crypto import (
    encrypt_secret as _encrypt_secret,
)
from noema.adapters.storage.sqlite_base import SqliteStoreBase, synchronized
from noema.core.models import FrozenModel


class LlmProfileSummary(FrozenModel):
    """Public metadata for an LLM configuration without exposing the API key."""

    id: str
    name: str
    model: str
    base_url: str
    source: Literal["env", "ui"] = "ui"
    is_active: bool = False
    updated_at: str


class SqliteLlmStore(SqliteStoreBase):
    """Persist encrypted user-added OpenAI-compatible LLM configurations."""

    def __init__(self, db_path: str = ":memory:") -> None:
        super().__init__(db_path)
        self._master_key = _derive_master_key(db_path)
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_profiles (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    encrypted_api_key TEXT NOT NULL,
                    model TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    @synchronized
    def list_profiles(self) -> list[LlmProfileSummary]:
        cur = self._conn.execute(
            """
            SELECT id, name, model, base_url, is_active, updated_at
            FROM llm_profiles
            ORDER BY is_active DESC, updated_at DESC
            """
        )
        return [
            LlmProfileSummary(
                id=row[0],
                name=row[1],
                model=row[2],
                base_url=row[3],
                source="ui",
                is_active=bool(row[4]),
                updated_at=row[5],
            )
            for row in cur.fetchall()
        ]

    @synchronized
    def save_profile(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        activate: bool = True,
    ) -> LlmProfileSummary:
        clean_model = model.strip()
        clean_url = base_url.strip().rstrip("/")
        clean_name = name.strip() or clean_model
        now = datetime.now(UTC).isoformat()
        row = self._conn.execute(
            "SELECT id FROM llm_profiles WHERE model = ? LIMIT 1",
            (clean_model,),
        ).fetchone()
        profile_id = row[0] if row else f"llm-{uuid.uuid4().hex[:8]}"
        encrypted = _encrypt_secret(api_key.strip(), self._master_key)
        if activate:
            self._conn.execute("UPDATE llm_profiles SET is_active = 0")
        self._conn.execute(
            """
            INSERT INTO llm_profiles
                (id, name, base_url, encrypted_api_key, model, is_active, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                base_url = excluded.base_url,
                encrypted_api_key = excluded.encrypted_api_key,
                model = excluded.model,
                is_active = excluded.is_active,
                updated_at = excluded.updated_at
            """,
            (profile_id, clean_name, clean_url, encrypted, clean_model, int(activate), now),
        )
        self._conn.commit()
        return LlmProfileSummary(
            id=profile_id,
            name=clean_name,
            model=clean_model,
            base_url=clean_url,
            source="ui",
            is_active=activate,
            updated_at=now,
        )

    @synchronized
    def get_active_secret(self) -> tuple[LlmProfileSummary, str] | None:
        row = self._conn.execute(
            """
            SELECT id, name, model, base_url, encrypted_api_key, is_active, updated_at
            FROM llm_profiles
            WHERE is_active = 1
            ORDER BY updated_at DESC
            LIMIT 1
            """
        ).fetchone()
        if not row:
            return None
        summary = LlmProfileSummary(
            id=row[0], name=row[1], model=row[2], base_url=row[3], source="ui", is_active=bool(row[5]), updated_at=row[6]
        )
        return summary, _decrypt_secret(row[4], self._master_key)

    @synchronized
    def get_by_model_secret(self, model: str) -> tuple[LlmProfileSummary, str] | None:
        row = self._conn.execute(
            """
            SELECT id, name, model, base_url, encrypted_api_key, is_active, updated_at
            FROM llm_profiles
            WHERE model = ?
            ORDER BY is_active DESC, updated_at DESC
            LIMIT 1
            """,
            (model,),
        ).fetchone()
        if not row:
            return None
        summary = LlmProfileSummary(
            id=row[0], name=row[1], model=row[2], base_url=row[3], source="ui", is_active=bool(row[5]), updated_at=row[6]
        )
        return summary, _decrypt_secret(row[4], self._master_key)

    @synchronized
    def activate_model(self, model: str) -> bool:
        self._conn.execute("UPDATE llm_profiles SET is_active = 0")
        cur = self._conn.execute("UPDATE llm_profiles SET is_active = 1 WHERE model = ?", (model,))
        self._conn.commit()
        return cur.rowcount > 0

    @synchronized
    def clear_active(self) -> None:
        self._conn.execute("UPDATE llm_profiles SET is_active = 0")
        self._conn.commit()

    @synchronized
    def delete_profile(self, profile_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM llm_profiles WHERE id = ?", (profile_id,))
        self._conn.commit()
        return cur.rowcount > 0
