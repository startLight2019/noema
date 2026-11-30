"""Deterministic query execution pipeline: compile -> read-only execute -> mask -> hash."""

from __future__ import annotations

from typing import Any, Protocol

from noema.core.compiler import compile_exploratory, compile_governed
from noema.core.masking import apply_column_masks, compute_snapshot_hash
from noema.core.models import (
    CompiledQuery,
    Dialect,
    FrozenModel,
    QueryContract,
    SemanticDomain,
    UserContext,
)


class ReadOnlyExecutor(Protocol):
    """Minimal protocol satisfied by DatasourceAdapter without coupling core to adapters."""

    dialect: Dialect

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        ...


class QueryExecutionResult(FrozenModel):
    """Immutable, auditable execution snapshot returned by the deterministic kernel."""

    compiled: CompiledQuery
    columns: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    row_count: int
    snapshot_hash: str


def _finalize_execution(
    compiled: CompiledQuery,
    adapter: ReadOnlyExecutor,
) -> QueryExecutionResult:
    raw_columns, raw_rows = adapter.execute_read_only(compiled.sql)
    visible_columns, masked_rows = apply_column_masks(raw_columns, raw_rows, compiled.column_masks)
    snapshot_hash = compute_snapshot_hash(visible_columns, masked_rows)
    return QueryExecutionResult(
        compiled=compiled,
        columns=tuple(visible_columns),
        rows=tuple(masked_rows),
        row_count=len(masked_rows),
        snapshot_hash=snapshot_hash,
    )


def execute_governed_query(
    contract: QueryContract,
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
) -> QueryExecutionResult:
    """Compile a Track A QueryContract and execute it through a read-only adapter."""
    compiled = compile_governed(contract, domain, user_context, dialect=adapter.dialect)
    return _finalize_execution(compiled, adapter)


def execute_exploratory_query(
    raw_sql: str,
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
    max_limit: int = 5000,
) -> QueryExecutionResult:
    """Validate/wrap Track B exploratory SQL and execute it through a read-only adapter."""
    compiled = compile_exploratory(
        raw_sql, domain, user_context, dialect=adapter.dialect, max_limit=max_limit
    )
    return _finalize_execution(compiled, adapter)
