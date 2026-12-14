"""Data freshness probe: physical max timestamp per dataset via the governed gateway."""

from __future__ import annotations

import logging
import time
from typing import Any

from noema.core.compiler import compile_exploratory
from noema.core.models import SemanticDomain, UserContext

_LOGGER = logging.getLogger("noema.freshness")
_TTL_SECONDS = 300.0


def _resolve_time_column(ds: Any) -> str | None:
    """Map the logical default_time_field to its physical column via dimension defs."""
    if not ds.default_time_field:
        return None
    for dim in ds.dimensions:
        if dim.name == ds.default_time_field:
            return dim.column
    return ds.default_time_field


def _probe_sql(table: str, column: str) -> str:
    return f"SELECT MAX({column}) AS latest_ts FROM {table}"


class FreshnessCache:
    """Per-dataset latest data timestamp with a short TTL."""

    def __init__(self, ttl_seconds: float = _TTL_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._cache: dict[str, dict[str, Any]] = {}
        self._fetched_at = 0.0

    def invalidate(self) -> None:
        """Clear cached freshness timestamps (e.g. after switching datasource or workspace)."""
        self._cache.clear()
        self._fetched_at = 0.0

    def get_or_probe(
        self, domain: SemanticDomain, user_context: UserContext, dialect: str, executor: Any
    ) -> list[dict[str, Any]]:
        if not domain.datasets or not getattr(executor, "is_configured", True):
            return []
        now = time.monotonic()
        if self._cache and now - self._fetched_at < self._ttl:
            return list(self._cache.values())
        results: list[dict[str, Any]] = []
        seen_tables: set[str] = set()
        probe_user = user_context.model_copy(update={"allow_exploratory_sql": True})
        for ds in domain.datasets:
            time_column = _resolve_time_column(ds)
            if not time_column or ds.table in seen_tables:
                continue
            seen_tables.add(ds.table)
            entry: dict[str, Any] = {"dataset": ds.name, "table": ds.table, "latest_ts": None}
            try:
                sql = _probe_sql(ds.table, time_column)
                compiled = compile_exploratory(sql, domain, probe_user, dialect=dialect)
                _columns, rows = executor.execute_read_only(compiled.sql)
                if rows and rows[0].get("latest_ts") is not None:
                    entry["latest_ts"] = str(rows[0]["latest_ts"])
                    entry["time_field"] = ds.default_time_field
            except Exception as exc:  # noqa: BLE001 - freshness是辅助信息，不阻断问数
                _LOGGER.warning("freshness probe failed for %s: %s", ds.table, exc)
                entry["error"] = str(exc)[:120]
            results.append(entry)
        self._cache = {r["dataset"]: r for r in results}
        self._fetched_at = now
        return results
