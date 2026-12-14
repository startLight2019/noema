"""Tests for publish datasource sync and UI/env LLM configuration management."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from noema.adapters.storage.datasource_store import SqliteDatasourceStore
from noema.adapters.storage.llm_store import SqliteLlmStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.llm import OpenAICompatibleClient
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.app import create_app
from noema.core.models import SemanticDomain
from noema.server import SqliteDemoAdapter, build_runtime_app


def _clear_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("NOEMA_LLM_API_KEY", "NOEMA_LLM_BASE_URL", "NOEMA_LLM_MODEL", "NOEMA_LLM_MODELS"):
        monkeypatch.delenv(key, raising=False)


def test_publish_with_datasource_url_switches_holder_adapter_and_queries_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from noema.api import routes_studio_db
    from noema.core.profiler import ColumnSchema, TableSchema

    old_db = tmp_path / "old_demo.db"
    eechat_db = tmp_path / "eechat.db"
    with sqlite3.connect(eechat_db) as conn:
        conn.execute("CREATE TABLE chat_sessions (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
        conn.executemany(
            "INSERT INTO chat_sessions (id, title) VALUES (?, ?)",
            [(1, "session-a"), (2, "session-b")],
        )
        conn.commit()

    class _TargetSqliteAdapter:
        dialect = "postgres"

        def __init__(self, url: str, dialect: str = "postgres") -> None:
            assert "eechat.db" in url
            self.db_path = eechat_db
            self.disposed = False

        def list_tables(self, schema: str | None = None) -> list[str]:
            return ["chat_sessions"]

        def inspect_table(self, table_name: str, schema: str | None = None) -> TableSchema:
            return TableSchema(
                name=table_name,
                columns=(
                    ColumnSchema(name="id", data_type="INTEGER", primary_key=True),
                    ColumnSchema(name="title", data_type="TEXT"),
                ),
            )

        def execute_read_only(self, sql: str):
            with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
                cur = conn.execute(sql)
                cols = [d[0] for d in cur.description or ()]
                rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
                return cols, rows

        def dispose(self) -> None:
            self.disposed = True

    monkeypatch.setattr(routes_studio_db, "SqlAlchemyDatasourceAdapter", _TargetSqliteAdapter)

    old_adapter = SqliteDemoAdapter(old_db)
    domain = SemanticDomain(version=1, domain="sales", datasets=())
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=old_adapter,
        datasource_store=SqliteDatasourceStore(str(tmp_path / "ds.db")),
    )
    client = TestClient(app)

    yaml_text = """version: 1
domain: eechat
datasets:
  - name: chat_sessions
    datasource: eechat
    table: chat_sessions
    dimensions:
      - name: title
        column: title
        type: string
    metrics:
      - name: row_count
        label: 会话数
        expression: COUNT(*)
        additive: false
"""
    resp = client.post(
        "/api/v1/studio/modeling/publish",
        json={
            "yaml_text": yaml_text,
            "glossary_md": "",
            "datasource_url": "postgresql+psycopg://user@localhost:5432/eechat.db",
            "datasource_name": "eechat",
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["domain"] == "eechat"
    assert "eechat.db" in payload["datasource"]
    assert isinstance(app.state.holder.adapter, _TargetSqliteAdapter)

    query_resp = client.post(
        "/api/v1/query/contract?session_id=s-sync",
        headers={"X-Noema-Roles": "ADMIN"},
        json={
            "dataset": "chat_sessions",
            "metrics": ["row_count"],
            "dimensions": [],
            "filters": [],
            "limit": 50,
        },
    )
    assert query_resp.status_code == 200, query_resp.text
    q_data = query_resp.json()
    assert q_data["rows"][0]["row_count"] == 2


def test_llm_store_encrypts_api_keys_on_disk(tmp_path: Path) -> None:
    db_file = tmp_path / "noema_llms.db"
    store = SqliteLlmStore(str(db_file))
    secret = "sk-plain-secret-key-do-not-leak-98765"
    summary = store.save_profile(
        name="自定义通道",
        base_url="https://example.invalid/v1",
        api_key=secret,
        model="custom-model-v1",
        activate=True,
    )
    assert summary.model == "custom-model-v1"
    store.close()
    raw_bytes = db_file.read_bytes()
    assert secret.encode("utf-8") not in raw_bytes
    assert b"enc:v2:" in raw_bytes
    reopened = SqliteLlmStore(str(db_file))
    restored = reopened.get_active_secret()
    assert restored is not None
    assert restored[1] == secret
    reopened.close()


def test_empty_env_starts_in_demo_and_ui_llm_persists_across_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_llm_env(monkeypatch)
    data_dir = tmp_path / "data"
    empty_env = tmp_path / ".env.empty"
    empty_env.write_text("", encoding="utf-8")

    app1 = build_runtime_app(data_dir=data_dir, env_path=empty_env)
    client1 = TestClient(app1)
    m_res = client1.get("/api/v1/models").json()
    assert m_res["mode"] == "demo"
    assert m_res["models"] == []

    save_res = client1.post(
        "/api/v1/models/configs",
        json={
            "name": "DeepSeek 自配",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-ui-only-1234",
            "model": "ui-deepseek",
            "activate": True,
            "test_connection": False,
        },
    )
    assert save_res.status_code == 200, save_res.text
    saved = save_res.json()
    assert saved["mode"] == "llm"
    assert saved["active_model"] == "ui-deepseek"
    assert isinstance(app1.state.holder.orchestrator.llm, OpenAICompatibleClient)

    app2 = build_runtime_app(data_dir=data_dir, env_path=empty_env)
    client2 = TestClient(app2)
    configs2 = client2.get("/api/v1/models/configs").json()
    assert configs2["mode"] == "llm"
    assert configs2["active_model"] == "ui-deepseek"
    assert configs2["models"] == ["ui-deepseek"]
    assert "api_key" not in str(configs2)

    ui_id = configs2["configs"][0]["id"]
    del_res = client2.delete(f"/api/v1/models/configs/{ui_id}")
    assert del_res.status_code == 200
    assert del_res.json()["mode"] == "demo"
    assert del_res.json()["models"] == []


def test_env_llm_takes_priority_over_ui_and_cannot_be_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("NOEMA_LLM_API_KEY", "sk-env-master")
    monkeypatch.setenv("NOEMA_LLM_BASE_URL", "https://env-gateway.local/v1")
    monkeypatch.setenv("NOEMA_LLM_MODEL", "env-primary")
    monkeypatch.setenv("NOEMA_LLM_MODELS", "env-primary,env-secondary")

    data_dir = tmp_path / "data"
    empty_env = tmp_path / ".env.empty"
    empty_env.write_text("", encoding="utf-8")

    app = build_runtime_app(data_dir=data_dir, env_path=empty_env)
    client = TestClient(app)

    init_cfg = client.get("/api/v1/models/configs").json()
    assert init_cfg["mode"] == "llm"
    assert init_cfg["active_model"] == "env-primary"
    assert init_cfg["configs"][0]["source"] == "env"
    assert init_cfg["configs"][0]["readonly"] is True

    deny_del = client.delete("/api/v1/models/configs/env:env-primary")
    assert deny_del.status_code == 400

    override_res = client.post(
        "/api/v1/models/configs",
        json={
            "base_url": "https://ui-override.local/v1",
            "api_key": "sk-ui-override",
            "model": "env-primary",
            "activate": True,
            "test_connection": False,
        },
    )
    assert override_res.status_code == 200
    assert override_res.json()["overridden_by_env"] is True
    assert app.state.holder.orchestrator.llm.base_url == "https://env-gateway.local/v1"

    extra_res = client.post(
        "/api/v1/models/configs",
        json={
            "name": "备用 UI 模型",
            "base_url": "https://ui-extra.local/v1",
            "api_key": "sk-ui-extra",
            "model": "ui-extra",
            "activate": True,
            "test_connection": False,
        },
    )
    assert extra_res.status_code == 200
    assert extra_res.json()["overridden_by_env"] is False
    assert extra_res.json()["active_model"] == "ui-extra"
    assert app.state.holder.orchestrator.llm.base_url == "https://ui-extra.local/v1"

    back_res = client.post("/api/v1/models/active", json={"model": "env-primary"})
    assert back_res.status_code == 200
    assert app.state.holder.orchestrator.llm.base_url == "https://env-gateway.local/v1"
