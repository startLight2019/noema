"""Deterministic insight narrative and follow-up suggestions."""

from __future__ import annotations

import pathlib
from pathlib import Path

from noema.agent.turn_builders import build_execution_turn
from noema.core import load_semantic_domain
from noema.core.executor import QueryExecutionResult, execute_governed_query
from noema.core.insights import build_insight_narrative, suggest_followups
from noema.core.models import CompiledQuery, QueryContract, TimeRange, UserContext
from noema.core.state import SessionQueryState

_ROOT = Path(__file__).resolve().parents[1]
_DEMO = _ROOT / "examples" / "demo" / "sales_domain.yaml"
_E2E_DB = pathlib.Path("/tmp/noema_insight_e2e.db")


def _make_result(columns, rows) -> QueryExecutionResult:
    return QueryExecutionResult(
        compiled=CompiledQuery(
            sql="SELECT 1", track="governed", dialect="postgres", tables=(), applied_row_policies=()
        ),
        columns=tuple(columns),
        rows=tuple(rows),
        row_count=len(rows),
        snapshot_hash="x",
    )


def test_narrative_empty_rows() -> None:
    result = _make_result(["gmv"], [])
    assert "未返回数据" in build_insight_narrative(result, None)


def test_narrative_leader_and_share() -> None:
    result = _make_result(
        ["region", "gmv"],
        [
            {"region": "华东", "gmv": 6000},
            {"region": "华北", "gmv": 3000},
            {"region": "华南", "gmv": 1000},
        ],
    )
    text = build_insight_narrative(result, None)
    assert "共 3 行" in text
    assert "华东" in text and "60%" in text
    assert "最低为「华南」" in text


def test_narrative_time_trend() -> None:
    result = _make_result(
        ["order_date", "gmv"],
        [
            {"order_date": "2026-01", "gmv": 1000},
            {"order_date": "2026-02", "gmv": 1500},
            {"order_date": "2026-03", "gmv": 2000},
        ],
    )
    text = build_insight_narrative(result, None)
    assert "上升" in text and "+100.0%" in text


def test_suggestions_swap_dimension_and_metric() -> None:
    domain = load_semantic_domain(_DEMO)
    contract = QueryContract(
        dataset="sales_order",
        metrics=("gmv",),
        dimensions=("region",),
        time_range=TimeRange(start="2026-01-01", end="2026-04-08"),
    )
    result = _make_result(["region", "gmv"], [{"region": "华东", "gmv": 100}])
    suggestions = suggest_followups(result, contract, domain)
    assert any("渠道" in s for s in suggestions)
    assert any("下单日期" in s for s in suggestions)
    assert any("订单数" in s for s in suggestions)
    assert len(suggestions) <= 3


def test_suggestions_without_contract() -> None:
    result = _make_result(["gmv"], [{"gmv": 1}])
    assert suggest_followups(result, None, None) == ()


def test_narrative_and_followups_use_chinese_domain_labels() -> None:
    domain = load_semantic_domain(_DEMO)
    contract = QueryContract(dataset="sales_order", metrics=("gmv",), dimensions=("region",))
    result = _make_result(
        ["region", "gmv"],
        [{"region": "华东", "gmv": 6000}, {"region": "华北", "gmv": 4000}],
    )
    text = build_insight_narrative(result, contract, domain)
    suggestions = suggest_followups(result, contract, domain)
    assert "成交额" in text
    assert "大区" in text
    assert any("看看各大区的" in s for s in suggestions)


def test_end_to_end_turn_carries_insight_and_suggestions() -> None:
    from noema.server import SqliteDemoAdapter

    domain = load_semantic_domain(_DEMO)
    adapter = SqliteDemoAdapter(_E2E_DB)
    contract = QueryContract(dataset="sales_order", metrics=("gmv",), dimensions=("region",))
    execution = execute_governed_query(contract, domain, UserContext(user_id="t"), adapter)
    _state, turn = build_execution_turn(
        session_id="s",
        prev=SessionQueryState(session_id="s"),
        question="各大区成交额",
        execution=execution,
        contract=contract,
        source="governed",
        summary="ok",
        events=[],
        attempts=1,
        domain=domain,
    )
    assert "💡" in turn.summary
    assert len(turn.suggested_questions) > 0
    assert any(e.type == "CUSTOM" and e.payload.get("name") == "suggestions" for e in turn.events)


def teardown_module(_module) -> None:
    _E2E_DB.unlink(missing_ok=True)
