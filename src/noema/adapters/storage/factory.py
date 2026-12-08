"""Persistence backend factory switching AuditSink and SessionStore via NOEMA_PG_DSN."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import create_engine

from noema.adapters.interfaces import AuditSink, SessionStore, discover_plugins
from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.pg_audit_store import PostgresAuditStore
from noema.adapters.storage.pg_session_store import PostgresSessionStore
from noema.adapters.storage.session_store import SqliteSessionStore

_LOGGER = logging.getLogger("noema.storage")


def _safe_dsn_label(dsn: str) -> str:
    parsed = urlparse(dsn)
    scheme = parsed.scheme.split("+", 1)[0] or "db"
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    db = parsed.path.lstrip("/") or "default"
    return f"{scheme}://{host}{port}/{db}"


def build_runtime_persistence(data_dir: Path) -> tuple[SessionStore, AuditSink, str]:
    """Select PostgreSQL (when NOEMA_PG_DSN is set) or SQLite stores for session & audit."""
    pg_dsn = os.environ.get("NOEMA_PG_DSN", "").strip()
    audit_plugins = discover_plugins("noema.audit_sinks")
    audit_plugin = os.environ.get("NOEMA_AUDIT_PLUGIN", "").strip()

    if pg_dsn:
        engine = create_engine(pg_dsn, pool_pre_ping=True, future=True)
        session_store: SessionStore = PostgresSessionStore(pg_dsn, engine=engine)
        audit_store: AuditSink = (
            audit_plugins[audit_plugin]()
            if audit_plugin and audit_plugin in audit_plugins
            else PostgresAuditStore(pg_dsn, engine=engine)
        )
        _LOGGER.info("已启用 PostgreSQL 持久化后端 (%s)", _safe_dsn_label(pg_dsn))
        return session_store, audit_store, "postgres"

    session_store = SqliteSessionStore(str(data_dir / "noema_sessions.db"))
    audit_store = (
        audit_plugins[audit_plugin]()
        if audit_plugin and audit_plugin in audit_plugins
        else SqliteAuditStore(str(data_dir / "noema_audit.db"))
    )
    return session_store, audit_store, "sqlite"
