"""SQLAlchemy-backed read-only datasource adapter for MySQL and PostgreSQL."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any
from urllib.parse import quote_plus

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlglot import exp

from noema.adapters.interfaces import DatasourceAdapter
from noema.core.models import Dialect
from noema.core.profiler import ColumnSchema, ForeignKeySchema, TableSchema

logger = logging.getLogger(__name__)


class SqlAlchemyDatasourceAdapter(DatasourceAdapter):
    """Read-only SQL execution and schema probing adapter for MySQL and PostgreSQL."""

    def __init__(
        self,
        url: str,
        dialect: Dialect,
        *,
        timeout_ms: int = 15_000,
    ) -> None:
        self.url = url
        self.dialect: Dialect = dialect
        self.timeout_ms = timeout_ms
        self.engine: Engine = create_engine(url, pool_pre_ping=True, future=True)

    def dispose(self) -> None:
        """Close underlying connection pool."""
        self.engine.dispose()

    def _apply_session_guards(self, conn: Any) -> None:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        if self.dialect == "postgres":
            conn.execute(text(f"SET LOCAL statement_timeout = {int(self.timeout_ms)}"))
        else:
            try:
                conn.execute(text(f"SET SESSION max_execution_time = {int(self.timeout_ms)}"))
            except SQLAlchemyError as exc:
                logger.debug("Skipping max_execution_time guard: %s", exc)

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        """Execute a compiled read-only SQL query inside a read-only transaction."""
        with self.engine.begin() as conn:
            self._apply_session_guards(conn)
            result = conn.execute(text(sql))
            columns = list(result.keys())
            rows = [
                {
                    col: float(val) if isinstance(val, Decimal) else val
                    for col, val in zip(columns, row, strict=True)
                }
                for row in result.fetchall()
            ]
            return columns, rows

    def list_tables(self, schema: str | None = None) -> list[str]:
        """List accessible physical table names."""
        inspector = inspect(self.engine)
        return sorted(inspector.get_table_names(schema=schema))

    def inspect_table(self, table_name: str, schema: str | None = None) -> TableSchema:
        """Inspect column metadata, primary keys, foreign keys, and table comment."""
        inspector = inspect(self.engine)
        pk_cols = set(inspector.get_pk_constraint(table_name, schema=schema).get("constrained_columns") or [])
        columns = tuple(
            ColumnSchema(
                name=col["name"],
                data_type=str(col["type"]),
                nullable=bool(col.get("nullable", True)),
                primary_key=col["name"] in pk_cols,
                comment=str(col.get("comment") or ""),
            )
            for col in inspector.get_columns(table_name, schema=schema)
        )
        fks: list[ForeignKeySchema] = []
        for fk in inspector.get_foreign_keys(table_name, schema=schema):
            constrained = fk.get("constrained_columns") or []
            referred = fk.get("referred_columns") or []
            ref_table = fk.get("referred_table")
            if ref_table and len(constrained) == 1 and len(referred) == 1:
                fks.append(
                    ForeignKeySchema(
                        column=constrained[0],
                        referred_table=ref_table,
                        referred_column=referred[0],
                    )
                )
        comment_info = inspector.get_table_comment(table_name, schema=schema)
        return TableSchema(
            name=table_name,
            comment=str(comment_info.get("text") or ""),
            columns=columns,
            foreign_keys=tuple(fks),
        )

    def sample_column_values(
        self,
        table_name: str,
        column_name: str,
        limit: int = 10,
    ) -> list[str]:
        """Safely fetch distinct non-null sample values using sqlglot identifier quoting."""
        col_ident = exp.column(column_name, quoted=True)
        tbl_ident = exp.table_(table_name, quoted=True)
        query = (
            exp.select(col_ident)
            .distinct()
            .from_(tbl_ident)
            .where(col_ident.is_(exp.null()).not_())
            .limit(int(limit))
        )
        sql = query.sql(dialect=self.dialect)
        _, rows = self.execute_read_only(sql)
        return [str(next(iter(row.values()))) for row in rows if row]


_MYSQL_SYSTEM_DBS = frozenset({"information_schema", "mysql", "performance_schema", "sys"})


def list_server_databases(
    dialect: Dialect,
    host: str,
    port: int | None,
    username: str,
    password: str,
) -> list[str]:
    """Connect to a MySQL or PostgreSQL server and list non-system business databases."""
    resolved_port = port or (3306 if dialect == "mysql" else 5432)
    user_q = quote_plus(username)
    auth = f"{user_q}:{quote_plus(password)}" if password else user_q
    if dialect == "mysql":
        url = f"mysql+pymysql://{auth}@{host}:{resolved_port}/?charset=utf8mb4"
        sql = "SHOW DATABASES"
    else:
        url = f"postgresql+psycopg://{auth}@{host}:{resolved_port}/postgres"
        sql = "SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY datname"
    engine = create_engine(url, pool_pre_ping=True, future=True)
    try:
        with engine.connect() as conn:
            names = [str(row[0]) for row in conn.execute(text(sql)).fetchall()]
        if dialect == "mysql":
            return sorted(n for n in names if n.lower() not in _MYSQL_SYSTEM_DBS)
        return sorted(n for n in names if n)
    finally:
        engine.dispose()
