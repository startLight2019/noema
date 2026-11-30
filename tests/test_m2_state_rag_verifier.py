"""Unit tests for explicit follow-up state, knowledge retrieval, verifier, and sandbox."""

from datetime import date

import pytest

from noema.core import (
    AnalysisClaim,
    ContractPatch,
    FilterClause,
    GoldenExample,
    InMemoryKnowledgeStore,
    QueryContract,
    TimeRange,
    TrustedAsset,
    apply_contract_patch,
    verify_analysis_claims,
)
from noema.sandbox import SandboxPolicy, run_analysis_code


def test_apply_contract_patch_merges_and_clears_deterministically() -> None:
    base = QueryContract(
        dataset="sales_order",
        metrics=("gmv",),
        dimensions=("region",),
        time_range=TimeRange(start=date(2026, 1, 1), end=date(2026, 3, 31)),
        time_grain="month",
        filters=(
            FilterClause(field="region", op="eq", value="华东"),
            FilterClause(field="channel", op="eq", value="线上"),
        ),
        limit=100,
    )
    patch = ContractPatch(
        dimensions=("channel",),
        add_filters=(FilterClause(field="region", op="eq", value="华北"),),
        remove_filter_fields=("channel",),
        clear_time_grain=True,
        limit=50,
    )
    merged = apply_contract_patch(base, patch)
    assert merged.metrics == ("gmv",)
    assert merged.dimensions == ("channel",)
    assert merged.time_grain is None
    assert merged.time_range == base.time_range
    assert merged.limit == 50
    assert len(merged.filters) == 1
    assert merged.filters[0].field == "region"
    assert merged.filters[0].value == "华北"


def test_knowledge_store_matches_trusted_assets_and_retrieves_examples() -> None:
    gmv_contract = QueryContract(dataset="sales_order", metrics=("gmv",), dimensions=("region",))
    cnt_contract = QueryContract(dataset="sales_order", metrics=("order_cnt",), dimensions=("channel",))
    store = InMemoryKnowledgeStore(
        trusted_assets=(
            TrustedAsset(
                id="asset-gmv-region",
                title="各大区成交额看板",
                trigger_phrases=("查看各大区成交额", "各大区销售额统计"),
                contract=gmv_contract,
            ),
        ),
        golden_examples=(
            GoldenExample(question="各渠道订单量是多少", contract=cnt_contract),
            GoldenExample(question="按大区统计总成交额", contract=gmv_contract),
        ),
    )

    exact = store.match_trusted_asset("查看各大区成交额")
    assert exact is not None
    assert exact.id == "asset-gmv-region"

    near = store.match_trusted_asset("查看各大区成交额情况", threshold=0.75)
    assert near is not None
    assert near.id == "asset-gmv-region"

    assert store.match_trusted_asset("完全无关的问题") is None

    examples = store.retrieve_examples("渠道订单量排名", top_k=1)
    assert len(examples) == 1
    assert examples[0].contract == cnt_contract


def test_verify_analysis_claims_passes_and_catches_tampering() -> None:
    rows = [
        {"group": "华东", "base": 100.0, "current": 130.0, "delta": 30.0, "share": 0.6},
        {"group": "华北", "base": 80.0, "current": 100.0, "delta": 20.0, "share": 0.4},
    ]
    totals = {"net_delta": 50.0}
    claims = [
        AnalysisClaim(kind="sum_equals", row_field="delta", total_key="net_delta"),
        AnalysisClaim(kind="share_sum", row_field="share", expected_share_sum=1.0),
        AnalysisClaim(kind="delta_consistent", row_field="delta"),
    ]
    report = verify_analysis_claims(rows, totals, claims)
    assert report.passed is True
    assert report.checked_count == 3

    tampered = verify_analysis_claims(rows, {"net_delta": 999.0}, claims)
    assert tampered.passed is False
    assert len(tampered.violations) == 1
    assert tampered.violations[0].kind == "sum_equals"


def test_sandbox_enforces_production_policy_and_runs_in_dev_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("noema.sandbox.runner.shutil.which", lambda _: None)
    with pytest.raises(RuntimeError, match="Production sandbox requires Docker or Podman"):
        run_analysis_code("print('hi')", [{"a": 1}], SandboxPolicy(env="production"))

    with pytest.raises(RuntimeError, match="allow_local_dev=True"):
        run_analysis_code(
            "print('hi')",
            [{"a": 1}],
            SandboxPolicy(env="development", allow_local_dev=False),
        )

    code = (
        "import json\n"
        "from pathlib import Path\n"
        "rows = json.loads(Path('input/snapshot.json').read_text(encoding='utf-8'))\n"
        "total = sum(r['val'] for r in rows)\n"
        "Path('output/result.json').write_text(json.dumps({'total': total}), encoding='utf-8')\n"
    )
    res = run_analysis_code(
        code,
        [{"val": 10}, {"val": 25}],
        SandboxPolicy(env="development", allow_local_dev=True),
    )
    assert res.ok is True
    assert res.mode == "local_dev"
    assert res.output == {"total": 35}
    assert "not container-isolated" in res.warning
