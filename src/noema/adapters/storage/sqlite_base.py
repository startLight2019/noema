"""Thread-safe SQLite connection factory and base store mixin (WAL + RLock)."""

from __future__ import annotations

import functools
import logging
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

_logger = logging.getLogger("noema.storage")


def open_sqlite_connection(db_path: str = ":memory:") -> sqlite3.Connection:
    """Open a thread-safe SQLite connection with WAL, busy timeout, and Row factory."""
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    if db_path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def synchronized[F: Callable[..., Any]](method: F) -> F:
    """Serialize access to a SqliteStoreBase method via ``self._lock``."""

    @functools.wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


class SqliteStoreBase:
    """Base class giving SQLite stores an RLock, WAL connection, and safe close()."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = open_sqlite_connection(db_path)

    def close(self) -> None:
        """Close the underlying SQLite connection cleanly under lock."""
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error as exc:
                _logger.debug("SQLite close ignored for %s: %s", self._db_path, exc)
