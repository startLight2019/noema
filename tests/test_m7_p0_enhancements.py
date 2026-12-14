"""Tests for M7-A P0 enhancements: cross-table JOINs, encrypted datasource persistence, and XLSX export."""

from __future__ import annotations

import sqlite3
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from noema.adapters.storage.datasource_store import SqliteDatasourceStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.app import create_app
from noema.core.compiler import compile_governed
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.executor import execute_governed_query
from noema.core.models import (
    DimensionDef,
    FilterClause,
    MetricDef,
    QueryContract,
    RelationDef,
    RowPolicy,
    SemanticDataset,
    SemanticDomain,
    UserContext,
)
from noema.server import SqliteDemoAdapter, build_runtime_app


def _multi_table_domain() -> SemanticDomain:
    orders = SemanticDataset(
        name="sales_order",
        datasource="demo",
        table="dws_sales_order",
        default_time_field="order_dt",
        dimensions=(
            DimensionDef(name="order_dt", column="order_dt", type="date"),
            DimensionDef(name="region", column="region_name", type="string"),
        ),
        metrics=(
            MetricDef(name="gmv", label="成交额", expression="SUM(pay_amount)", additive=True),
        ),
        relations=(
            RelationDef(
                target="region_dim",
                join_type="LEFT",
                on="dws_sales_order.region_name = dim_region_meta.region_name",
            ),
        ),
    )
    region_meta = SemanticDataset(
        name="region_dim",
        datasource="demo",
        table="dim_region_meta",
        dimensions=(
            DimensionDef(name="region", column="region_name", type="string"),
            DimensionDef(name="manager", column="manager_name", type="string"),
            DimensionDef(name="tier", column="region_tier", type="string"),
        ),
        metrics=(),
    )
    return SemanticDomain(version=1, domain="multi_sales", datasets=(orders, region_meta))


def test_cross_table_join_compiles_executes_and_enforces_both_rls(tmp_path: Path) -> None:
    db_path = tmp_path / "join_demo.db"
    adapter = SqliteDemoAdapter(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS dim_region_meta (region_name TEXT PRIMARY KEY, manager_name TEXT, region_tier TEXT)"
        )
        conn.executemany(
            "INSERT OR REPLACE INTO dim_region_meta VALUES (?, ?, ?)",
            [
                ("华东", "张明", "T1"),
                ("华北", "李静", "T1"),
                ("华南", "王涛", "T2"),
                ("西南", "陈雪", "T2"),
            ],
        )
        conn.commit()

    domain = _multi_table_domain()
    contract = QueryContract(
        dataset="sales_order",
        dimensions=["region_dim.manager"],
        metrics=["gmv"],
        filters=[FilterClause(field="region_dim.tier", op="eq", value="T1")],
    )
    admin_ctx = UserContext(user_id="admin", roles=("ADMIN",), allowed_datasets=None)
    res_admin = execute_governed_query(contract, domain, admin_ctx, adapter)
    assert res_admin.compiled.tables == ("dws_sales_order", "dim_region_meta")
    assert {r["region_dim__manager"] for r in res_admin.rows} == {"张明", "李静"}

    # Enforce RLS on related table too
    rls_ctx = UserContext(
        user_id="u1",
        roles=("ANALYST",),
        allowed_datasets=frozenset({"sales_order", "region_dim"}),
        row_policies=(RowPolicy(dataset="region_dim", expression="manager_name = '李静'"),),
    )
    res_rls = execute_governed_query(contract, domain, rls_ctx, adapter)
    assert [r["region_dim__manager"] for r in res_rls.rows] == ["李静"]

    # Block access if joined target dataset is outside allowed_datasets
    denied_ctx = UserContext(
        user_id="u2",
        roles=("LIMITED",),
        allowed_datasets=frozenset({"sales_order"}),
    )
    with pytest.raises(PermissionDeniedError):
        compile_governed(contract, domain, denied_ctx, "postgres")

    # Block undeclared relations fail-closed
    bad_contract = QueryContract(
        dataset="sales_order",
        dimensions=["unknown_dim.manager"],
        metrics=["gmv"],
    )
    with pytest.raises(ContractValidationError):
        compile_governed(bad_contract, domain, admin_ctx, "postgres")


def test_datasource_store_encrypts_credentials_and_persists_across_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "noema_datasources.db"
    store = SqliteDatasourceStore(str(db_file))
    secret_url = "mysql+pymysql://admin:SuperSecretPwd99@127.0.0.1:3306/sales_db"
    saved = store.save_and_activate(
        secret_url,
        name="加密零售库",
        dialect="mysql",
        label="mysql · 127.0.0.1:3306/sales_db",
    )
    assert saved.is_active is True

    # Flush WAL before inspecting persisted SQLite bytes directly
    store.close()
    raw_bytes = db_file.read_bytes()
    assert b"SuperSecretPwd99" not in raw_bytes
    assert b"enc:v2:" in raw_bytes

    # Reload from disk using persisted .noema_key
    reopened = SqliteDatasourceStore(str(db_file))
    active = reopened.get_active_url()
    assert active is not None
    assert active[0].name == "加密零售库"
    assert active[1] == secret_url

    # API list & delete flow
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("NOEMA_DOMAIN_YAML", str(root / "examples" / "demo" / "sales_domain.yaml"))
    monkeypatch.delenv("NOEMA_DATASOURCE_URL", raising=False)
    app = build_runtime_app(data_dir=tmp_path, env_path=tmp_path / ".missing.env")
    client = TestClient(app)
    profiles = client.get("/api/v1/studio/datasources").json()
    assert len(profiles) == 1
    assert "SuperSecretPwd99" not in str(profiles)
    assert client.delete(f"/api/v1/studio/datasources/{saved.id}").status_code == 200
    assert client.get("/api/v1/studio/datasources").json() == []


def test_export_xlsx_endpoint_returns_data_and_audit_metadata(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    from noema.core.semantic import load_semantic_domain

    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
    )
    client = TestClient(app)
    resp = client.post(
        "/api/v1/export/xlsx",
        headers={"x-user-role": "ADMIN"},
        json={
            "title": "大区销售分析",
            "question": "各区成交额",
            "columns": ["region", "gmv"],
            "rows": [{"region": "华东", "gmv": 10100.0}, {"region": "华北", "gmv": 4800.0}],
            "sql": "SELECT region_name AS region, SUM(pay_amount) AS gmv FROM dws_sales_order GROUP BY 1",
            "track": "governed",
            "snapshot_hash": "sha256:test123",
        },
    )
    assert resp.status_code == 200
    assert "spreadsheetml" in resp.headers["content-type"]
    wb = load_workbook(BytesIO(resp.content))
    assert "口径与审计说明" in wb.sheetnames
    data_ws = wb.worksheets[0]
    assert data_ws.cell(1, 1).value == "region"
    assert data_ws.cell(2, 1).value == "华东"
    assert data_ws.cell(2, 2).value == 10100.0
    meta_ws = wb["口径与审计说明"]
    meta_vals = {meta_ws.cell(r, 1).value: meta_ws.cell(r, 2).value for r in range(2, meta_ws.max_row + 1)}
    assert meta_vals["快照 Hash"] == "sha256:test123"
    assert "ADMIN" in str(meta_vals["操作角色"])


def test_custom_published_domain_persists_across_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from noema.adapters.storage.sqlite_store import SqliteGovernanceStore
    from noema.core.semantic import dump_semantic_domain

    custom_ds = SemanticDataset(
        name="erp_orders",
        datasource="erp_db",
        table="dws_sales_order",
        default_time_field="order_dt",
        dimensions=(DimensionDef(name="region", column="region_name", type="string"),),
        metrics=(MetricDef(name="amt", label="订单金额", expression="SUM(pay_amount)", additive=True),),
    )
    custom_domain = SemanticDomain(version=1, domain="my_erp", datasets=(custom_ds,))
    store = SqliteGovernanceStore(str(tmp_path / "noema_governance.db"))
    store.save_semantic_yaml("my_erp", dump_semantic_domain(custom_domain))
    store.close()

    monkeypatch.delenv("NOEMA_DOMAIN_YAML", raising=False)
    monkeypatch.delenv("NOEMA_DATASOURCE_URL", raising=False)
    app = build_runtime_app(data_dir=tmp_path, env_path=tmp_path / ".missing.env")
    client = TestClient(app)
    res = client.get("/api/v1/semantic/yaml")
    assert res.status_code == 200
    assert res.json()["domain"] == "my_erp"


def test_discover_databases_and_runtime_logs_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import noema.api.routes_studio_db as studio_db_mod

    monkeypatch.delenv("NOEMA_DOMAIN_YAML", raising=False)
    monkeypatch.delenv("NOEMA_DATASOURCE_URL", raising=False)
    monkeypatch.setattr(
        studio_db_mod,
        "list_server_databases",
        lambda **_kw: ["analytics_dw", "erp_prod"],
    )
    app = build_runtime_app(data_dir=tmp_path, env_path=tmp_path / ".missing.env")
    client = TestClient(app)
    resp = client.post(
        "/api/v1/studio/datasource/databases",
        json={
            "dialect": "mysql",
            "host": "127.0.0.1",
            "port": 3306,
            "username": "readonly",
            "password": "TopSecretDbPassword!",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["databases"] == ["analytics_dw", "erp_prod"]

    logs_resp = client.get("/api/v1/system/logs?limit=50")
    assert logs_resp.status_code == 200
    entries = logs_resp.json()
    assert len(entries) > 0
    joined = "\n".join(e["message"] for e in entries)
    assert "/api/v1/studio/datasource/databases" in joined
    assert "TopSecretDbPassword!" not in joined
