"""M3 tests covering governance storage, semantic hot-reload, demo server, and L2 50-case eval."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eval.runner import run_benchmark
from noema.adapters.storage import SqliteGovernanceStore
from noema.agent.llm import _should_trust_env
from noema.agent.prompts import build_planner_prompts
from noema.core import (
    InMemoryKnowledgeStore,
    QueryContract,
    SessionQueryState,
    load_semantic_domain,
)
from noema.server import build_runtime_app, load_dotenv


def test_l2_50_case_benchmark_passes_completely() -> None:
    summary = run_benchmark()
    assert summary["total_cases"] == 50
    assert summary["security_pass_rate"] == 1.0
    assert summary["pass_rate"] == 1.0, f"Failures: {summary['failures']}"


def test_sqlite_governance_store_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "gov.db"
    store = SqliteGovernanceStore(str(db_path))
    try:
        contract = QueryContract(dataset="sales_order", metrics=("gmv",), dimensions=("region",))
        item = store.add_feedback(
            session_id="s1",
            question="各大区成交额对比",
            sql="SELECT region_name, SUM(pay_amount) FROM dws_sales_order GROUP BY 1",
            contract=contract,
            note="校准测试",
        )
        assert item.status == "pending"
        assert len(store.list_feedback(status="pending")) == 1

        updated = store.update_feedback_status(item.id, "approved")
        assert updated.status == "approved"

        store.save_semantic_yaml("sales", "version: 1\ndomain: sales\n")
        assert store.load_semantic_yaml("sales") == "version: 1\ndomain: sales\n"
    finally:
        store.close()


def test_runtime_app_end_to_end_demo_pills_semantic_and_feedback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in (
        "NOEMA_LLM_API_KEY",
        "NOEMA_LLM_BASE_URL",
        "NOEMA_LLM_MODEL",
        "NOEMA_LLM_MODELS",
        "NOEMA_DATASOURCE_URL",
        "NOEMA_DOMAIN_YAML",
    ):
        monkeypatch.delenv(var, raising=False)
    app = build_runtime_app(
        data_dir=tmp_path,
        env_path=tmp_path / ".missing.env",
        workspace_mode="demo",
    )
    client = TestClient(app)

    assert client.get("/health").json() == {
        "status": "ok",
        "domain": "sales",
        "llm_mode": "demo",
        "active_model": "RuleBasedDemoLlm",
        "dialect": "postgres",
        "datasource": "sqlite · demo_sales.db",
        "auth_mode": "dev",
        "workspace_mode": "demo",
    }

    assets = client.get("/api/v1/trusted-assets").json()
    assert len(assets) >= 2

    # 1. Stream natural language query (rule-based zero-config demo mode)
    stream_resp = client.post(
        "/api/v1/query/stream",
        json={"session_id": "demo-1", "question": "按月看成交额和订单量趋势"},
    )
    assert stream_resp.status_code == 200
    assert "result_snapshot" in stream_resp.text
    assert "DATE_TRUNC" in stream_resp.text

    # 2. Zero-LLM Query Pills direct contract execution
    pill_resp = client.post(
        "/api/v1/query/contract",
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["channel"], "limit": 5},
    )
    assert pill_resp.status_code == 200
    assert pill_resp.json()["row_count"] == 3  # 线上, 线下, 大客户

    # 3. Semantic YAML invalid payload rejected, valid payload hot-reloads
    bad_yaml = client.put("/api/v1/semantic/yaml", json={"yaml_text": "invalid: [::"})
    assert bad_yaml.status_code == 400

    current_yaml = client.get("/api/v1/semantic/yaml").json()["yaml_text"]
    good_yaml = client.put("/api/v1/semantic/yaml", json={"yaml_text": current_yaml})
    assert good_yaml.status_code == 200
    assert good_yaml.json()["ok"] is True

    # 4. Feedback submission and promotion to GoldenExample
    fb = client.post(
        "/api/v1/feedback",
        json={
            "session_id": "demo-1",
            "question": "华南大客户渠道销售总额",
            "sql": "SELECT SUM(pay_amount) FROM dws_sales_order",
            "contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["channel"]},
            "note": "验证沉淀",
        },
    )
    assert fb.status_code == 200
    fb_id = fb.json()["id"]

    promoted = client.post(f"/api/v1/feedback/{fb_id}/promote")
    assert promoted.status_code == 200
    assert promoted.json()["ok"] is True
    assert promoted.json()["golden_example_count"] >= 3


def test_dotenv_loading_and_runtime_model_switching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in (
        "NOEMA_LLM_API_KEY",
        "NOEMA_LLM_BASE_URL",
        "NOEMA_LLM_MODEL",
        "NOEMA_LLM_MODELS",
        "NOEMA_DATASOURCE_URL",
        "NOEMA_DOMAIN_YAML",
    ):
        monkeypatch.delenv(var, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "NOEMA_LLM_BASE_URL=http://127.0.0.1:9999/v1/chat/completions\n"
        "NOEMA_LLM_API_KEY='test-key'\n"
        "NOEMA_LLM_MODEL=Model-A\n"
        "NOEMA_LLM_MODELS=Model-A,Model-B\n",
        encoding="utf-8",
    )
    load_dotenv(env_file)

    app = build_runtime_app(data_dir=tmp_path / "data", env_path=env_file, workspace_mode="demo")
    client = TestClient(app)

    models_info = client.get("/api/v1/models").json()
    assert models_info == {
        "mode": "llm",
        "active_model": "Model-A",
        "models": ["Model-A", "Model-B"],
        "dialect": "postgres",
        "datasource": "sqlite · demo_sales.db",
        "auth_mode": "dev",
    }
    switched = client.post("/api/v1/models/active", json={"model": "Model-B"})
    assert switched.status_code == 200
    assert switched.json()["active_model"] == "Model-B"

    invalid = client.post("/api/v1/models/active", json={"model": "Unknown"})
    assert invalid.status_code == 400


def test_planner_prompts_include_schema_and_error_feedback() -> None:
    domain = load_semantic_domain(
        Path(__file__).resolve().parent.parent / "examples" / "demo" / "sales_domain.yaml"
    )
    sys_p, usr_p = build_planner_prompts(
        "对比线上和线下渠道的客单价",
        domain,
        SessionQueryState(session_id="p1"),
        InMemoryKnowledgeStore(),
        "Invalid field",
    )
    assert '"action": "query"' in sys_p
    assert "Invalid field" in usr_p
    assert "sales_order" in usr_p


def test_should_trust_env_bypasses_proxy_for_private_hosts() -> None:
    assert _should_trust_env("http://127.0.0.1:8080/v1/chat/completions") is False
    assert _should_trust_env("http://10.0.0.5:18888/v1/chat/completions") is False
    assert _should_trust_env("http://localhost:11434/v1") is False
    assert _should_trust_env("https://api.deepseek.com/v1/chat/completions") is True
