"""Tests for LLM transient retry, structured error diagnostics, trace API, and session sync."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from noema.agent.diagnostics import TraceRecorder, sanitize_sensitive_text
from noema.agent.llm import LlmGatewayError, OpenAICompatibleClient
from noema.agent.orchestrator import NoemaOrchestrator
from noema.agent.prompts import build_planner_prompts
from noema.api.app import create_app
from noema.core.models import UserContext
from noema.core.semantic import load_semantic_domain
from noema.core.state import SessionQueryState
from noema.core.trusted_assets import InMemoryKnowledgeStore
from noema.server import SqliteDemoAdapter


def _load_demo_domain():
    root = Path(__file__).resolve().parents[1]
    return load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")


def test_openai_client_retries_transient_connection_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake_post(
        self: OpenAICompatibleClient,
        url: str,
        headers: dict[str, str],
        system_prompt: str,
        user_prompt: str,
        *,
        use_json_format: bool,
    ) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadError("[Errno 54] Connection reset by peer")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"action":"query"}'}}]},
        )

    monkeypatch.setattr(OpenAICompatibleClient, "_post_completion", fake_post)
    client = OpenAICompatibleClient(
        base_url="http://127.0.0.1:9999/v1/chat/completions",
        api_key="test-key",
        model="TestModel",
        max_transport_retries=2,
        retry_backoff_seconds=0.0,
    )
    out = client.complete_json("sys", "usr")
    assert calls == 2
    assert out == {"action": "query"}


def test_openai_client_raises_structured_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def always_fail(
        self: OpenAICompatibleClient,
        url: str,
        headers: dict[str, str],
        system_prompt: str,
        user_prompt: str,
        *,
        use_json_format: bool,
    ) -> httpx.Response:
        raise ConnectionResetError(54, "Connection reset by peer")

    monkeypatch.setattr(OpenAICompatibleClient, "_post_completion", always_fail)
    client = OpenAICompatibleClient(
        base_url="http://127.0.0.1:9999/v1/chat/completions",
        api_key="secret-token",
        model="TestModel",
        max_transport_retries=1,
        retry_backoff_seconds=0.0,
    )
    with pytest.raises(LlmGatewayError) as exc_info:
        client.complete_json("sys", "usr")
    assert exc_info.value.category == "network_error"
    assert exc_info.value.attempts == 2
    assert "secret-token" not in exc_info.value.endpoint


def test_orchestrator_error_detail_and_debug_traces_api(tmp_path: Path) -> None:
    class FailingGatewayLlm:
        model = "GatewayTestModel"

        def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
            raise LlmGatewayError(
                "连接重置",
                category="network_error",
                model="GatewayTestModel",
                endpoint="http://127.0.0.1:18888/v1/chat/completions",
                attempts=3,
                raw_error="ReadError: [Errno 54] Connection reset by peer",
                hint="请检查网关状态",
            )

    domain = _load_demo_domain()
    adapter = SqliteDemoAdapter(tmp_path / "demo.db")
    recorder = TraceRecorder(tmp_path / "traces.jsonl")
    orch = NoemaOrchestrator(llm=FailingGatewayLlm())
    app = create_app(
        orchestrator=orch,
        domain=domain,
        adapter=adapter,
        trace_recorder=recorder,
        llm_mode="llm",
        available_models=["GatewayTestModel"],
        active_model="GatewayTestModel",
    )

    client = TestClient(app)
    with client.stream("POST", "/api/v1/query/stream", json={"session_id": "s1", "question": "测试断连"}) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "network_error" in body
    assert "[Errno 54]" in body

    traces = client.get("/api/v1/debug/traces?only_errors=true").json()
    assert len(traces) == 1
    assert traces[0]["error_detail"]["category"] == "network_error"
    assert traces[0]["error_detail"]["trace_id"].startswith("tr-")

    # Direct contract execution with x-session-id updates orchestrator state for subsequent turns
    direct = client.post(
        "/api/v1/query/contract",
        headers={"x-session-id": "s-drill"},
        json={
            "dataset": "sales_order",
            "metrics": ["gmv"],
            "dimensions": ["channel"],
            "filters": [{"field": "region", "op": "eq", "value": "华东"}],
            "order_by": [],
            "limit": 500,
        },
    )
    assert direct.status_code == 200
    assert orch.get_state("s-drill").last_contract is not None
    assert orch.get_state("s-drill").last_contract.dimensions == ("channel",)


def test_prompts_inject_current_date_and_sanitize_url() -> None:
    domain = _load_demo_domain()
    _, usr = build_planner_prompts(
        "上个月销售额",
        domain,
        SessionQueryState(session_id="s1"),
        InMemoryKnowledgeStore(),
        None,
    )
    payload = json.loads(usr)
    assert payload["current_date"] == date.today().isoformat()
    masked = sanitize_sensitive_text("mysql+pymysql://root:mysecretpass@127.0.0.1:3306/db")
    assert "mysecretpass" not in masked
    assert "root:***@" in masked
    # Keep unused UserContext import verified cleanly via normal compile smoke
    assert UserContext(user_id="u1").user_id == "u1"


def test_demo_and_empty_domain_presets_load_cleanly() -> None:
    from noema.core.models import DimensionDef, MetricDef, SemanticDataset, SemanticDomain
    from noema.demo_presets import (
        build_default_knowledge,
        default_pulse_rule,
        resolve_glossary_files,
    )

    root = Path(__file__).resolve().parents[1]
    demo_path = root / "examples" / "demo" / "sales_domain.yaml"
    demo_domain = load_semantic_domain(demo_path)
    demo_k = build_default_knowledge(demo_domain)
    assert len(demo_k.trusted_assets) == 2
    assert len(demo_k.golden_examples) == 2
    demo_rule = default_pulse_rule(demo_domain)
    assert demo_rule is not None and demo_rule.dataset == "sales_order"
    glossary = resolve_glossary_files(demo_path)
    assert glossary and glossary[0].parent.name == "demo"

    # Empty workspace returns empty knowledge and no default pulse rule
    empty_domain = SemanticDomain(version=1, domain="workspace", datasets=())
    empty_k = build_default_knowledge(empty_domain)
    assert empty_k.trusted_assets == ()
    assert empty_k.golden_examples == ()
    assert default_pulse_rule(empty_domain) is None

    # Custom domain gets one generic overview asset and no hardcoded sales pulse rule
    custom_domain = SemanticDomain(
        version=1,
        domain="orders_bi",
        datasets=(
            SemanticDataset(
                name="orders",
                datasource="prod_pg",
                table="orders",
                dimensions=(DimensionDef(name="city", column="city", type="string"),),
                metrics=(MetricDef(name="amount", label="订单金额", expression="SUM(amount)"),),
            ),
        ),
    )
    custom_k = build_default_knowledge(custom_domain)
    assert len(custom_k.trusted_assets) == 1
    assert custom_k.trusted_assets[0].contract.dataset == "orders"
    assert default_pulse_rule(custom_domain) is None
