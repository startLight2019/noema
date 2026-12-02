"""Encrypted SQLite store for user-onboarded read-only datasource profiles."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

from noema.core.models import Dialect, FrozenModel


class DatasourceProfileSummary(FrozenModel):
    """Public metadata for a saved datasource connection without credentials."""

    id: str
    name: str
    dialect: Dialect
    label: str
    is_active: bool
    updated_at: str


def _derive_master_key(db_path: str) -> bytes:
    env_key = os.environ.get("NOEMA_SECRET_KEY", "").strip()
    if env_key:
        return hashlib.sha256(env_key.encode("utf-8")).digest()
    if db_path == ":memory:":
        return secrets.token_bytes(32)
    key_file = Path(db_path).resolve().parent / ".noema_key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        raw = key_file.read_text(encoding="utf-8").strip()
        if raw:
            return hashlib.sha256(raw.encode("utf-8")).digest()
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return hashlib.sha256(generated.encode("utf-8")).digest()


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    chunks: list[bytes] = []
    counter = 0
    total = 0
    while total < length:
        digest = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        chunks.append(digest)
        total += len(digest)
        counter += 1
    return b"".join(chunks)[:length]


def _encrypt_secret(plaintext: str, master_key: bytes) -> str:
    enc_key = hashlib.sha256(master_key + b"enc").digest()
    mac_key = hashlib.sha256(master_key + b"mac").digest()
    nonce = secrets.token_bytes(16)
    data = plaintext.encode("utf-8")
    stream = _keystream(enc_key, nonce, len(data))
    cipher = bytes(a ^ b for a, b in zip(data, stream, strict=True))
    tag = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    return f"enc:v1:{nonce.hex()}:{cipher.hex()}:{tag.hex()}"


def _decrypt_secret(token: str, master_key: bytes) -> str:
    parts = token.split(":")
    if len(parts) != 5 or parts[0] != "enc" or parts[1] != "v1":
        raise ValueError("Unsupported encrypted datasource credential format.")
    nonce = bytes.fromhex(parts[2])
    cipher = bytes.fromhex(parts[3])
    tag = bytes.fromhex(parts[4])
    enc_key = hashlib.sha256(master_key + b"enc").digest()
    mac_key = hashlib.sha256(master_key + b"mac").digest()
    expected = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Datasource credential integrity check failed.")
    stream = _keystream(enc_key, nonce, len(cipher))
    plain = bytes(a ^ b for a, b in zip(cipher, stream, strict=True))
    return plain.decode("utf-8")


class SqliteDatasourceStore:
    """Persist encrypted datasource connection URLs and track active datasource."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._master_key = _derive_master_key(db_path)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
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

    def delete_profile(self, profile_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM datasource_profiles WHERE id = ?", (profile_id,))
        self._conn.commit()
        return cur.rowcount > 0
