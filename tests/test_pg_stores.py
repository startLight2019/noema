"""Tests for SQLAlchemy PG-ready AuditSink & SessionStore with workspace_id & indexes."""

from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from noema.adapters.storage import (
    PostgresAuditStore,
    PostgresSessionStore,
    SqliteAuditStore,
    SqliteSessionStore,
    build_runtime_persistence,
)
from noema.adapters.storage.pg_audit_store import audit_events_table
from noema.adapters.storage.pg_session_schema import chat_sessions_table, chat_turns_table
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.agent.schemas import TurnResult
from noema.api.app import create_app
from noema.core.models import QueryContract, UserContext
from noema.core.semantic import load_semantic_domain
from noema.core.state import SessionQueryState
from noema.server import SqliteDemoAdapter

_ROOT = Path(__file__).resolve().parents[1]
_DEMO_YAML = _ROOT / "examples" / "demo" / "sales_domain.yaml"


def test_pg_schema_ddl_contains_workspace_id_and_rfc_indexes() -> None:
    pg = postgresql.dialect()
    audit_ddl = str(CreateTable(audit_events_table).compile(dialect=pg))
    sess_ddl = str(CreateTable(chat_sessions_table).compile(dialect=pg))
    turn_ddl = str(CreateTable(chat_turns_table).compile(dialect=pg))

    for ddl in (audit_ddl, sess_ddl, turn_ddl):
        assert "workspace_id" in ddl
        assert "DEFAULT 'default'" in ddl

    all_indexes = {
        idx.name: str(CreateIndex(idx).compile(dialect=pg))
        for tbl in (audit_events_table, chat_sessions_table, chat_turns_table)
        for idx in tbl.indexes
    }
    assert "ix_audit_events_ws_id" in all_indexes
    assert "ix_chat_sessions_ws_pin_updated" in all_indexes
    assert "ix_chat_turns_ws_session_id" in all_indexes
    assert "workspace_id" in all_indexes["ix_chat_sessions_ws_pin_updated"]


def test_pg_stores_crud_and_workspace_isolation(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'pg_compat.db'}", future=True)
    try:
        audit = PostgresAuditStore(engine=engine)
        sessions = PostgresSessionStore(engine=engine)

        # Audit events filtered by workspace_id & action
        audit.record({
            "workspace_id": "ws_alpha",
            "user_id": "alice",
            "roles": ("ADMIN",),
            "action": "query",
            "dataset": "sales_order",
            "row_count": 4,
            "status": "ok",
        })
        audit.record({
            "workspace_id": "ws_beta",
            "user_id": "bob",
            "roles": ("REGIONAL_ANALYST",),
            "action": "export_xlsx",
            "dataset": "sales_order",
            "row_count": 2,
            "status": "ok",
        })
        assert len(audit.list_events(workspace_id="ws_alpha")) == 1
        assert audit.list_events(workspace_id="ws_alpha")[0].user_id == "alice"
        assert len(audit.list_events(workspace_id="ws_beta", action="export_xlsx")) == 1

        # SessionStore save, update, pin, restore, and workspace boundary check
        domain = load_semantic_domain(_DEMO_YAML)
        orch = NoemaOrchestrator(llm=RuleBasedDemoLlm())
        turn: TurnResult = orch.handle_turn(
            session_id="s-alpha",
            question="各大区成交额",
            domain=domain,
            user_context=UserContext(user_id="alice", roles=("ADMIN",)),
            adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        )
        sessions.save_turn("s-alpha", "各大区成交额", turn, workspace_id="ws_alpha")
        assert len(sessions.list_sessions(workspace_id="ws_alpha")) == 1
        assert len(sessions.list_sessions(workspace_id="ws_beta")) == 0
        assert sessions.get_session_detail("s-alpha", workspace_id="ws_beta") is None

        # Cross-workspace overwrite attempt raises PermissionError
        with pytest.raises(PermissionError):
            sessions.save_turn("s-alpha", "hijack", turn, workspace_id="ws_beta")

        updated = sessions.update_session(
            "s-alpha", title="华东复盘", is_pinned=True, workspace_id="ws_alpha"
        )
        assert updated is not None and updated.title == "华东复盘" and updated.is_pinned is True

        detail = sessions.get_session_detail("s-alpha", workspace_id="ws_alpha")
        assert detail is not None
        assert detail[0].turn_count == 1
        assert len(detail[2]) == 1

        next_state = SessionQueryState(
            session_id="s-alpha",
            turn_count=2,
            last_contract=QueryContract(dataset="sales_order", metrics=("gmv",)),
        )
        sessions.update_session_state("s-alpha", next_state, workspace_id="ws_alpha")
        detail2 = sessions.get_session_detail("s-alpha", workspace_id="ws_alpha")
        assert detail2 is not None and detail2[1] is not None and detail2[1].turn_count == 2

        assert sessions.delete_session("s-alpha", workspace_id="ws_beta") is False
        assert sessions.delete_session("s-alpha", workspace_id="ws_alpha") is True
        assert sessions.list_sessions(workspace_id="ws_alpha") == []
    finally:
        engine.dispose()


def test_build_runtime_persistence_switches_on_pg_dsn_and_wires_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Default without NOEMA_PG_DSN uses SQLite stores
    monkeypatch.delenv("NOEMA_PG_DSN", raising=False)
    monkeypatch.delenv("NOEMA_AUDIT_PLUGIN", raising=False)
    s_default, a_default, backend = build_runtime_persistence(tmp_path / "sqlite_dir")
    assert backend == "sqlite"
    assert isinstance(s_default, SqliteSessionStore)
    assert isinstance(a_default, SqliteAuditStore)

    # Setting NOEMA_PG_DSN switches both stores to SQLAlchemy Postgres*Store sharing one Engine
    dsn = f"sqlite:///{tmp_path / 'switched_pg.db'}"
    monkeypatch.setenv("NOEMA_PG_DSN", dsn)
    s_pg, a_pg, backend_pg = build_runtime_persistence(tmp_path / "unused")
    assert backend_pg == "postgres"
    assert isinstance(s_pg, PostgresSessionStore)
    assert isinstance(a_pg, PostgresAuditStore)
    assert s_pg._engine is a_pg._engine

    domain = load_semantic_domain(_DEMO_YAML)
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        session_store=s_pg,
        audit_store=a_pg,
    )
    client = TestClient(app)

    stream_res = client.post(
        "/api/v1/query/stream",
        json={"session_id": "pg-e2e-1", "question": "各大区成交额"},
    )
    assert stream_res.status_code == 200
    assert "event: RUN_FINISHED" in stream_res.text

    sess_list = client.get("/api/v1/sessions").json()
    assert any(s["id"] == "pg-e2e-1" for s in sess_list)

    logs = client.get("/api/v1/audit/logs?action=query").json()
    assert len(logs) == 1 and logs[0]["dataset"] == "sales_order"

    exp = client.get("/api/v1/audit/export")
    assert exp.status_code == 200
    wb = load_workbook(BytesIO(exp.content))
    assert wb.worksheets[0].max_row >= 2

    s_pg._engine.dispose()


@pytest.mark.skipif(
    not os.environ.get("NOEMA_TEST_PG_URL", "").strip(),
    reason="Set NOEMA_TEST_PG_URL to run live PostgreSQL store persistence test.",
)
def test_live_postgresql_audit_and_session_stores() -> None:
    dsn = os.environ["NOEMA_TEST_PG_URL"].strip()
    audit = PostgresAuditStore(dsn)
    sessions = PostgresSessionStore(dsn)
    try:
        audit.record({"user_id": "pg_live_probe", "action": "probe", "workspace_id": "ci_probe"})
        events = audit.list_events(workspace_id="ci_probe", limit=5)
        assert any(e.user_id == "pg_live_probe" for e in events)
        assert isinstance(sessions.list_sessions(workspace_id="ci_probe"), list)
    finally:
        audit.dispose()
        sessions.dispose()
