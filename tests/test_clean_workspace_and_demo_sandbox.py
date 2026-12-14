"""End-to-end tests for clean default workspace, isolated demo sandbox, and state isolation."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from noema.core.profiler import ColumnSchema, TableSchema
from noema.server import build_runtime_app

_CLEAN_ENV_VARS = (
    "NOEMA_MODE",
    "NOEMA_DATASOURCE_URL",
    "NOEMA_DOMAIN_YAML",
    "NOEMA_LLM_API_KEY",
    "NOEMA_LLM_BASE_URL",
    "NOEMA_LLM_MODEL",
    "NOEMA_LLM_MODELS",
    "NOEMA_PG_DSN",
)


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _CLEAN_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


class _SqliteTargetAdapter:
    """Lightweight SQLite-backed ReadOnlyExecutor simulating a user's real database."""

    def __init__(self, db_path: str | Path, dialect: str = "postgres") -> None:
        self.db_path = str(db_path)
        self.dialect = dialect
        self.disposed = False

    def list_tables(self, schema: str | None = None) -> list[str]:
        del schema
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        return [r[0] for r in rows]

    def inspect_table(self, name: str, schema: str | None = None) -> TableSchema:
        del schema
        with sqlite3.connect(self.db_path) as conn:
            cols = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        return TableSchema(
            name=name,
            columns=tuple(
                ColumnSchema(name=str(c[1]), data_type=str(c[2] or "TEXT"), primary_key=bool(c[5]))
                for c in cols
            ),
        )

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(sql)
            cols = [d[0] for d in cur.description or ()]
            rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
            return cols, rows

    def dispose(self) -> None:
        self.disposed = True


def _create_user_db(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE orders (order_id TEXT PRIMARY KEY, city TEXT, total_amt REAL, dt TEXT)"
        )
        conn.execute(
            "INSERT INTO orders VALUES ('O1', '杭州', 1200.0, '2026-11-01'), ('O2', '成都', 800.0, '2026-11-02')"
        )
        conn.commit()


def test_clean_startup_has_zero_demo_data_and_guides_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_env(monkeypatch)
    app = build_runtime_app(data_dir=tmp_path, env_path=tmp_path / ".missing.env")
    client = TestClient(app)

    assert not (tmp_path / "demo_sales.db").exists()
    assert not (tmp_path / "demo_sandbox").exists()

    health = client.get("/health").json()
    assert health["workspace_mode"] == "clean"
    assert health["domain"] == "workspace"
    assert health["datasource"] == ""

    ws = client.get("/api/v1/workspace/status").json()
    assert ws["workspace_mode"] == "clean"
    assert ws["has_datasource"] is False
    assert ws["has_semantic_model"] is False

    assert client.get("/api/v1/domain/metrics").json()["datasets"] == []
    assert [r["role_id"] for r in client.get("/api/v1/policies/roles").json()] == ["ADMIN"]
    assert client.get("/api/v1/pulse/rules").json() == []
    assert client.get("/api/v1/pulse/alerts").json() == []
    assert client.get("/api/v1/trusted-assets").json() == []
    assert client.get("/api/v1/studio/glossary").json()["glossary_md"] == ""
    assert client.get("/api/v1/datasource/freshness").json() == []

    resp = client.post(
        "/api/v1/query/stream",
        json={"session_id": "clean-s1", "question": "各大区成交额"},
    )
    assert resp.status_code == 200
    assert "RUN_ERROR" in resp.text
    assert "尚未接入业务数据" in resp.text


def test_demo_sandbox_enable_reset_and_disable_leaves_zero_residue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_env(monkeypatch)
    app = build_runtime_app(data_dir=tmp_path, env_path=tmp_path / ".missing.env")
    client = TestClient(app)

    enabled = client.post("/api/v1/workspace/demo/enable")
    assert enabled.status_code == 200, enabled.text
    ws_demo = enabled.json()
    assert ws_demo["workspace_mode"] == "demo"
    assert ws_demo["has_datasource"] is True
    assert ws_demo["has_semantic_model"] is True
    assert ws_demo["domain"] == "sales"
    assert (tmp_path / "demo_sandbox" / "demo_sales.db").exists()
    assert not (tmp_path / "demo_sales.db").exists()

    roles_demo = [r["role_id"] for r in client.get("/api/v1/policies/roles").json()]
    assert "REGIONAL_ANALYST" in roles_demo
    assert len(client.get("/api/v1/pulse/rules").json()) >= 1

    ask_resp = client.post(
        "/api/v1/query/stream",
        json={"session_id": "demo-s1", "question": "各大区成交额"},
    )
    assert ask_resp.status_code == 200
    assert "result_snapshot" in ask_resp.text
    assert len(client.get("/api/v1/sessions").json()) == 1

    # Reset clears demo-only sessions and restores fresh sandbox state
    reset_resp = client.post("/api/v1/workspace/demo/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json()["workspace_mode"] == "demo"
    assert client.get("/api/v1/sessions").json() == []

    # Disable demo returns cleanly to zero-residue workspace
    disabled = client.post("/api/v1/workspace/demo/disable")
    assert disabled.status_code == 200
    ws_clean = disabled.json()
    assert ws_clean["workspace_mode"] == "clean"
    assert ws_clean["has_datasource"] is False
    assert ws_clean["has_semantic_model"] is False
    assert client.get("/api/v1/domain/metrics").json()["datasets"] == []
    assert [r["role_id"] for r in client.get("/api/v1/policies/roles").json()] == ["ADMIN"]
    assert client.get("/api/v1/pulse/rules").json() == []
    assert client.get("/api/v1/pulse/alerts").json() == []
    assert client.get("/api/v1/sessions").json() == []
    assert client.get("/api/v1/studio/glossary").json()["glossary_md"] == ""


def test_env_datasource_without_domain_yaml_stays_empty_and_guides_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import noema.workspace_bundle as wb_mod

    _clear_env(monkeypatch)
    user_db = tmp_path / "user_biz.db"
    _create_user_db(user_db)
    monkeypatch.setenv("NOEMA_DATASOURCE_URL", f"postgresql+psycopg://user@localhost/{user_db}")
    monkeypatch.setattr(
        wb_mod,
        "SqlAlchemyDatasourceAdapter",
        lambda url, dialect="postgres": _SqliteTargetAdapter(str(user_db), dialect),
    )

    app = build_runtime_app(data_dir=tmp_path / "data", env_path=tmp_path / ".missing.env")
    client = TestClient(app)

    ws = client.get("/api/v1/workspace/status").json()
    assert ws["workspace_mode"] == "clean"
    assert ws["has_datasource"] is True
    assert ws["has_semantic_model"] is False
    assert client.get("/api/v1/domain/metrics").json()["datasets"] == []


def test_publish_clears_stale_docs_cache_never_revives_roles_and_guides_missing_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import noema.api.routes_studio_db as studio_db_mod
    import noema.workspace_bundle as wb_mod

    _clear_env(monkeypatch)
    user_db = tmp_path / "biz.db"
    _create_user_db(user_db)
    monkeypatch.setattr(
        studio_db_mod,
        "SqlAlchemyDatasourceAdapter",
        lambda url, dialect="postgres": _SqliteTargetAdapter(user_db, dialect),
    )
    monkeypatch.setattr(
        wb_mod,
        "SqlAlchemyDatasourceAdapter",
        lambda url, dialect="postgres": _SqliteTargetAdapter(user_db, dialect),
    )

    # Start in demo mode first, prime freshness cache & pulse alert, then publish a custom user domain
    app = build_runtime_app(
        data_dir=tmp_path / "data", env_path=tmp_path / ".missing.env", workspace_mode="demo"
    )
    client = TestClient(app)
    assert len(client.get("/api/v1/datasource/freshness").json()) == 1
    assert client.post("/api/v1/pulse/run", json={}).status_code == 200
    assert len(client.get("/api/v1/pulse/alerts").json()) == 1

    custom_yaml = """version: 1
domain: city_orders
datasets:
  - name: orders
    datasource: biz_db
    table: orders
    default_time_field: dt
    dimensions:
      - name: city
        column: city
        type: string
        aliases: ["城市"]
      - name: dt
        column: dt
        type: date
    metrics:
      - name: total_amt
        label: 订单总额
        expression: SUM(total_amt)
        additive: true
"""
    pub = client.post(
        "/api/v1/studio/modeling/publish",
        json={
            "yaml_text": custom_yaml,
            "glossary_md": "",
            "datasource_url": f"postgresql+psycopg://u@localhost/{user_db}",
            "datasource_name": "biz_db",
        },
    )
    assert pub.status_code == 200, pub.text
    assert pub.json()["domain"] == "city_orders"

    # Auto-exited demo sandbox, cleared demo glossary/alerts, invalidated freshness, no demo roles created
    ws = client.get("/api/v1/workspace/status").json()
    assert ws["workspace_mode"] == "clean"
    assert client.get("/api/v1/studio/glossary").json()["glossary_md"] == ""
    assert [r["role_id"] for r in client.get("/api/v1/policies/roles").json()] == ["ADMIN"]
    assert client.get("/api/v1/pulse/alerts").json() == []
    fresh = client.get("/api/v1/datasource/freshness").json()
    assert len(fresh) == 1 and fresh[0]["dataset"] == "orders"
    assert fresh[0]["latest_ts"] == "2026-11-02"

    # Without an LLM configured, asking a custom domain returns a clear LLM setup error (not unknown metric 'gmv')
    ask = client.post(
        "/api/v1/query/stream",
        json={"session_id": "biz-1", "question": "各城市订单总额"},
    )
    assert ask.status_code == 200
    assert "尚未配置推理大模型" in ask.text
    assert "unknown metric 'gmv'" not in ask.text.lower()

    # Restarting in clean mode restores the user's published custom domain cleanly
    restarted = build_runtime_app(data_dir=tmp_path / "data", env_path=tmp_path / ".missing.env")
    r_client = TestClient(restarted)
    r_ws = r_client.get("/api/v1/workspace/status").json()
    assert r_ws["workspace_mode"] == "clean"
    assert r_ws["domain"] == "city_orders"
    assert r_ws["has_datasource"] is True
    assert r_ws["has_semantic_model"] is True
