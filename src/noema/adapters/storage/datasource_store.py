"""Encrypted SQLite store for user-onboarded read-only datasource profiles."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from noema.adapters.storage.crypto import decrypt_secret, derive_master_key, encrypt_secret
from noema.adapters.storage.sqlite_base import SqliteStoreBase, synchronized
from noema.core.models import Dialect, FrozenModel

_derive_master_key = derive_master_key
_encrypt_secret = encrypt_secret
_decrypt_secret = decrypt_secret


class DatasourceProfileSummary(FrozenModel):
    """Public metadata for a saved datasource connection without credentials."""

    id: str
    name: str
    dialect: Dialect
    label: str
    is_active: bool
    updated_at: str


# Legacy crypto helpers extracted to noema.adapters.storage.crypto.


class SqliteDatasourceStore(SqliteStoreBase):
    """Persist encrypted datasource connection URLs and track active datasource."""

    def __init__(self, db_path: str = ":memory:") -> None:
        super().__init__(db_path)
        self._master_key = _derive_master_key(db_path)
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS datasource_profiles (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    dialect TEXT NOT NULL,
                    label TEXT NOT NULL,
                    encrypted_url TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    @synchronized
    def list_profiles(self) -> list[DatasourceProfileSummary]:
        cur = self._conn.execute(
            """
            SELECT id, name, dialect, label, is_active, updated_at
            FROM datasource_profiles
            ORDER BY is_active DESC, updated_at DESC
            """
        )
        return [
            DatasourceProfileSummary(
                id=row[0],
                name=row[1],
                dialect=row[2],
                label=row[3],
                is_active=bool(row[4]),
                updated_at=row[5],
            )
            for row in cur.fetchall()
        ]

    @synchronized
    def save_and_activate(
        self,
        url: str,
        *,
        name: str = "",
        dialect: Dialect,
        label: str,
        profile_id: str | None = None,
    ) -> DatasourceProfileSummary:
        now = datetime.now(UTC).isoformat()
        existing_id = profile_id
        if not existing_id:
            row = self._conn.execute(
                "SELECT id FROM datasource_profiles WHERE label = ? LIMIT 1",
                (label,),
            ).fetchone()
            existing_id = row[0] if row else f"ds-{uuid.uuid4().hex[:8]}"
        display_name = name.strip() or label
        encrypted = _encrypt_secret(url, self._master_key)
        self._conn.execute("UPDATE datasource_profiles SET is_active = 0")
        self._conn.execute(
            """
            INSERT INTO datasource_profiles
                (id, name, dialect, label, encrypted_url, is_active, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                dialect = excluded.dialect,
                label = excluded.label,
                encrypted_url = excluded.encrypted_url,
                is_active = 1,
                updated_at = excluded.updated_at
            """,
            (existing_id, display_name, dialect, label, encrypted, now),
        )
        self._conn.commit()
        return DatasourceProfileSummary(
            id=existing_id,
            name=display_name,
            dialect=dialect,
            label=label,
            is_active=True,
            updated_at=now,
        )

    @synchronized
    def get_profile_url(self, profile_id: str) -> tuple[DatasourceProfileSummary, str] | None:
        row = self._conn.execute(
            "SELECT id, name, dialect, label, encrypted_url, is_active, updated_at FROM datasource_profiles WHERE id = ?",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        url = _decrypt_secret(row[4], self._master_key)
        return (
            DatasourceProfileSummary(
                id=row[0],
                name=row[1],
                dialect=row[2],
                label=row[3],
                is_active=bool(row[5]),
                updated_at=row[6],
            ),
            url,
        )

    @synchronized
    def activate_profile(self, profile_id: str) -> tuple[DatasourceProfileSummary, str] | None:
        row = self._conn.execute(
            "SELECT id, name, dialect, label, encrypted_url, updated_at FROM datasource_profiles WHERE id = ?",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        url = _decrypt_secret(row[4], self._master_key)
        now = datetime.now(UTC).isoformat()
        self._conn.execute("UPDATE datasource_profiles SET is_active = 0")
        self._conn.execute(
            "UPDATE datasource_profiles SET is_active = 1, updated_at = ? WHERE id = ?",
            (now, profile_id),
        )
        self._conn.commit()
        return (
            DatasourceProfileSummary(
                id=row[0],
                name=row[1],
                dialect=row[2],
                label=row[3],
                is_active=True,
                updated_at=now,
            ),
            url,
        )

    @synchronized
    def get_active_url(self) -> tuple[DatasourceProfileSummary, str] | None:
        row = self._conn.execute(
            """
            SELECT id, name, dialect, label, encrypted_url, updated_at
            FROM datasource_profiles
            WHERE is_active = 1
            ORDER BY updated_at DESC
            LIMIT 1
            """
        ).fetchone()
        if not row:
            return None
        url = _decrypt_secret(row[4], self._master_key)
        return (
            DatasourceProfileSummary(
                id=row[0],
                name=row[1],
                dialect=row[2],
                label=row[3],
                is_active=True,
                updated_at=row[5],
            ),
            url,
        )

    @synchronized
    def delete_profile(self, profile_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM datasource_profiles WHERE id = ?", (profile_id,))
        self._conn.commit()
        return cur.rowcount > 0
