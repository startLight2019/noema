"""Integration tests for NoemaOrchestrator, FastAPI AG-UI endpoints, and MCPServer."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from noema.agent import NoemaOrchestrator
from noema.api import create_app
from noema.core import (
    Dialect,
    InMemoryKnowledgeStore,
    QueryContract,
    RowPolicy,
    TrustedAsset,
    UserContext,
    load_semantic_domain,
)
from noema.mcp import create_mcp_server

DEMO_YAML = Path(__file__).resolve().parent.parent / "examples" / "demo" / "sales_domain.yaml"


class _StubLlmClient:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.prompts: list[str] = []

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        del system_prompt
        self.calls += 1
        self.prompts.append(user_prompt)
        return self._responses.pop(0)


class _StubAdapter:
    dialect: Dialect = "postgres"

    def __init__(self) -> None:
        self.executed_sql: list[str] = []

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        self.executed_sql.append(sql)
        return ["region", "gmv"], [{"region": "华东", "gmv": 4100.0}]


def _admin_user() -> UserContext:
    return UserContext(
        user_id="tester",
        roles=("ADMIN",),
        allowed_datasets=None,
        allow_exploratory_sql=True,
    )


def test_orchestrator_trusted_asset_bypasses_llm() -> None:
    domain = load_semantic_domain(DEMO_YAML)
    asset = TrustedAsset(
        id="asset-1",
        title="大区成交额汇总",
        trigger_phrases=("各大区成交额",),
        contract=QueryContract(dataset="sales_order", metrics=("gmv",), dimensions=("region",)),
    )
    llm = _StubLlmClient([])
    adapter = _StubAdapter()
    orch = NoemaOrchestrator(llm=llm, knowledge=InMemoryKnowledgeStore(trusted_assets=(asset,)))

    turn = orch.handle_turn(
        session_id="s1",
        question="各大区成交额",
        domain=domain,
        user_context=_admin_user(),
        adapter=adapter,
    )
    assert turn.status == "completed"
    assert turn.source == "trusted_asset"
    assert llm.calls == 0
    assert turn.attempts == 0
    assert turn.execution is not None
    assert turn.execution.rows == ({"region": "华东", "gmv": 4100.0},)


def test_orchestrator_multiturn_query_patch_clarify_and_retry() -> None:
    domain = load_semantic_domain(DEMO_YAML)
    llm = _StubLlmClient([
        # Turn 1: first attempt fails validation, second attempt succeeds
        {
            "action": "query",
            "contract": {"dataset": "sales_order", "metrics": ["nonexistent_metric"]},
        },
        {
            "action": "query",
            "contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
            "explanation": "按大区汇总成交额",
        },
        # Turn 2: follow-up patch preserves metric 'gmv'
        {
            "action": "patch",
            "patch": {"dimensions": ["channel"], "limit": 20},
            "explanation": "改按渠道维度汇总",
        },
        # Turn 3: ambiguous question returns structured clarification
        {
            "action": "clarify",
            "clarification": {
                "question": "请确认“大客户”的金额口径",
                "options": [{"id": "opt1", "label": "单笔 >= 3000 元"}],
            },
        },
    ])
    adapter = _StubAdapter()
    orch = NoemaOrchestrator(llm=llm, max_retries=2)

    t1 = orch.handle_turn(
        session_id="s-multi",
        question="查各大区成交额",
        domain=domain,
        user_context=_admin_user(),
        adapter=adapter,
    )
    assert t1.status == "completed"
    assert t1.attempts == 2
    assert t1.state.last_contract is not None
    assert t1.state.last_contract.metrics == ("gmv",)

    t2 = orch.handle_turn(
        session_id="s-multi",
        question="按渠道拆呢",
        domain=domain,
        user_context=_admin_user(),
        adapter=adapter,
    )
    assert t2.status == "completed"
    assert t2.state.last_contract is not None
    assert t2.state.last_contract.metrics == ("gmv",)
    assert t2.state.last_contract.dimensions == ("channel",)
    assert t2.state.last_contract.limit == 20

    t3 = orch.handle_turn(
        session_id="s-multi",
        question="看看大客户表现",
        domain=domain,
        user_context=_admin_user(),
        adapter=adapter,
    )
    assert t3.status == "clarify"
    assert t3.clarification is not None
    assert t3.clarification.options[0].id == "opt1"


def test_orchestrator_permission_denied_does_not_retry() -> None:
    domain = load_semantic_domain(DEMO_YAML)
    llm = _StubLlmClient([
        {
            "action": "query",
            "contract": {"dataset": "sales_order", "metrics": ["gmv"]},
        },
        {
            "action": "query",
            "contract": {"dataset": "sales_order", "metrics": ["gmv"]},
        },
    ])
    restricted = UserContext(
        user_id="blocked",
        allowed_datasets=frozenset({"other_dataset"}),
    )
    orch = NoemaOrchestrator(llm=llm, max_retries=2)
    turn = orch.handle_turn(
        session_id="s-deny",
        question="查成交额",
        domain=domain,
        user_context=restricted,
        adapter=_StubAdapter(),
    )
    assert turn.status == "denied"
    assert turn.attempts == 1
    assert llm.calls == 1


def test_fastapi_endpoints_and_ag_ui_sse_stream() -> None:
    domain = load_semantic_domain(DEMO_YAML)
    llm = _StubLlmClient([
        {
            "action": "query",
            "contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
            "explanation": "查询完成",
        }
    ])
    adapter = _StubAdapter()
    orch = NoemaOrchestrator(llm=llm)
    app = create_app(orchestrator=orch, domain=domain, adapter=adapter)
    client = TestClient(app)

    assert client.get("/health").json() == {
        "status": "ok",
        "domain": "sales",
        "llm_mode": "demo",
        "active_model": "RuleBasedDemoLlm",
        "dialect": "postgres",
        "datasource": "sqlite · demo_sales.db",
        "auth_mode": "dev",
        "workspace_mode": "clean",
    }
    metrics_resp = client.get("/api/v1/domain/metrics")
    assert metrics_resp.status_code == 200
    assert metrics_resp.json()["datasets"][0]["name"] == "sales_order"

    stream_resp = client.post(
        "/api/v1/query/stream",
        json={"session_id": "web-1", "question": "查大区成交额"},
    )
    assert stream_resp.status_code == 200
    assert "event: RUN_STARTED" in stream_resp.text
    assert "event: RUN_FINISHED" in stream_resp.text

    pill_resp = client.post(
        "/api/v1/query/contract",
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"], "limit": 10},
    )
    assert pill_resp.status_code == 200
    assert pill_resp.json()["row_count"] == 1
    assert llm.calls == 1  # Zero extra LLM calls for /query/contract


def test_mcp_server_registers_and_runs_tools() -> None:
    domain = load_semantic_domain(DEMO_YAML)
    adapter = _StubAdapter()
    orch = NoemaOrchestrator(llm=_StubLlmClient([]))
    east_user = UserContext(
        user_id="mcp_east",
        allowed_datasets=frozenset({"sales_order"}),
        row_policies=(RowPolicy(dataset="sales_order", expression="region_name = '华东'"),),
    )
    server = create_mcp_server(
        orchestrator=orch,
        domain=domain,
        default_user_context=east_user,
        dialect="postgres",
        adapter=adapter,
    )

    async def _exercise() -> tuple[list[str], str]:
        tools = await server.list_tools()
        names = sorted(t.name for t in tools)
        res = await server.call_tool(
            "explain_contract",
            {"contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]}},
        )
        text = "".join(getattr(c, "text", "") for c in res.content)
        return names, text

    tool_names, explain_text = asyncio.run(_exercise())
    assert tool_names == [
        "ask_data",
        "explain_contract",
        "get_data_freshness",
        "investigate_why",
        "list_metrics",
        "run_contract",
        "search_glossary",
    ]
    parsed = json.loads(explain_text)
    assert "region_name = '华东'" in parsed["sql"]
