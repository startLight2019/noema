"""HTTP client adapter bridging Noema to an external Java JDBC Sidecar."""

from __future__ import annotations

from typing import Any

import httpx

from noema.adapters.interfaces import DatasourceAdapter
from noema.agent.llm import _should_trust_env
from noema.core.models import Dialect
from noema.core.profiler import ColumnSchema, ForeignKeySchema, TableSchema


class HttpJdbcDatasourceAdapter(DatasourceAdapter):
    """Connects Noema to enterprise Oracle/DM/Kingbase/Hive/Doris via a Java JDBC Sidecar."""

    def __init__(
        self,
        sidecar_url: str,
        *,
        dialect: Dialect = "postgres",
        api_token: str = "",
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.sidecar_url = sidecar_url.rstrip("/")
        self.dialect: Dialect = dialect
        self.api_token = api_token
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def _client(self) -> httpx.Client:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["X-Noema-Token"] = self.api_token
        return httpx.Client(
            base_url=self.sidecar_url,
            headers=headers,
            timeout=self.timeout_seconds,
            trust_env=_should_trust_env(self.sidecar_url),
            transport=self.transport,
        )

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        """Forward a compiled read-only SQL query to the Java JDBC Sidecar."""
        with self._client() as client:
            resp = client.post("/v1/query", json={"sql": sql})
            resp.raise_for_status()
            data = resp.json()
        columns = [str(c) for c in (data.get("columns") or [])]
        rows = [dict(r) for r in (data.get("rows") or [])]
        return columns, rows

    def list_tables(self) -> list[str]:
        """Fetch accessible table names from the JDBC sidecar metadata endpoint."""
        with self._client() as client:
            resp = client.get("/v1/tables")
            resp.raise_for_status()
            return [str(t) for t in resp.json()]

    def inspect_table(self, table_name: str) -> TableSchema:
        """Inspect a physical table's columns and foreign keys via the JDBC sidecar."""
        with self._client() as client:
            resp = client.get(f"/v1/tables/{table_name}")
            resp.raise_for_status()
            data = resp.json()
        columns = tuple(ColumnSchema.model_validate(c) for c in (data.get("columns") or []))
        fks = tuple(ForeignKeySchema.model_validate(fk) for fk in (data.get("foreign_keys") or []))
        return TableSchema(
            name=str(data.get("name") or table_name),
            comment=str(data.get("comment") or ""),
            columns=columns,
            foreign_keys=fks,
        )
