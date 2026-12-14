"""M4 tests covering multi-step Why engine, glossary retrieval, SDK/TUI, and Java JDBC adapter."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from noema.adapters.datasources import HttpJdbcDatasourceAdapter
from noema.core import (
    ContractValidationError,
    MarkdownDocIndex,
    RowPolicy,
    TimeRange,
    UserContext,
    WhyInvestigationRequest,
    investigate_why,
    load_semantic_domain,
)
from noema.sdk import NoemaClient
from noema.server import SqliteDemoAdapter, build_runtime_app
from noema.tui import format_table, run_single_command

ROOT = Path(__file__).resolve().parent.parent
DEMO_YAML = ROOT / "examples" / "demo" / "sales_domain.yaml"
DEMO_GLOSSARY = ROOT / "examples" / "demo" / "business_glossary.md"


def test_why_engine_multi_dimension_attribution_and_rls(tmp_path: Path) -> None:
    domain = load_semantic_domain(DEMO_YAML)
    adapter = SqliteDemoAdapter(tmp_path / "why_demo.db")
    admin = UserContext(user_id="admin", roles=("ADMIN",), allowed_datasets=None)

    req = WhyInvestigationRequest(
        dataset="sales_order",
        metric="gmv",
        base_period=TimeRange(start=date(2026, 1, 1), end=date(2026, 2, 28)),
        current_period=TimeRange(start=date(2026, 3, 1), end=date(2026, 4, 30)),
    )
    report = investigate_why(req, domain, admin, adapter)
    assert report.overall.previous == 7900.0
    assert report.overall.current == 12600.0
    assert report.overall.delta == 4700.0
    assert report.all_claims_verified is True
    assert report.primary_driver_dimension == "channel"
    assert len(report.breakdowns) == 2

    channel_bd = next(bd for bd in report.breakdowns if bd.dimension == "channel")
    assert channel_bd.top_driver == "大客户"
    assert channel_bd.top_drag == "线下"
    assert abs(channel_bd.attribution.total_delta - 4700.0) < 1e-6

    # Row-level security applies consistently across every drilldown SQL in Why engine
    east_only = UserContext(
        user_id="east_mgr",
        allowed_datasets=frozenset({"sales_order"}),
        row_policies=(RowPolicy(dataset="sales_order", expression="region_name = '华东'"),),
    )
    east_report = investigate_why(req, domain, east_only, adapter)
    assert east_report.overall.previous == 5600.0
    assert east_report.overall.current == 4500.0
    assert east_report.overall.delta == -1100.0
    assert east_report.all_claims_verified is True

    # Non-additive ratio metric must be rejected (fail-closed)
    bad_req = WhyInvestigationRequest(
        dataset="sales_order",
        metric="avg_order_value",
        base_period=TimeRange(start=date(2026, 1, 1), end=date(2026, 2, 28)),
        current_period=TimeRange(start=date(2026, 3, 1), end=date(2026, 4, 30)),
    )
    with pytest.raises(ContractValidationError, match="non-additive"):
        investigate_why(bad_req, domain, admin, adapter)


def test_markdown_doc_index_retrieves_glossary_sections() -> None:
    index = MarkdownDocIndex.from_files([DEMO_GLOSSARY])
    hits = index.search("大客户渠道怎么定义", top_k=2)
    assert len(hits) >= 1
    assert any("大客户" in hit.chunk.heading or "大客户" in hit.chunk.content for hit in hits)


def test_sdk_tui_and_analysis_routes_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("NOEMA_LLM_API_KEY", "NOEMA_LLM_BASE_URL", "NOEMA_LLM_MODEL", "NOEMA_LLM_MODELS"):
        monkeypatch.delenv(var, raising=False)
    app = build_runtime_app(
        data_dir=tmp_path,
        env_path=tmp_path / ".missing.env",
        workspace_mode="demo",
    )
    test_client = TestClient(app)

    def _asgi_bridge(req: httpx.Request) -> httpx.Response:
        resp = test_client.request(
            req.method,
            str(req.url),
            headers=dict(req.headers),
            content=req.content,
        )
        return httpx.Response(resp.status_code, headers=resp.headers, content=resp.content)

    sdk = NoemaClient("http://testserver", transport=httpx.MockTransport(_asgi_bridge))

    assert sdk.health()["status"] == "ok"
    assert sdk.list_metrics()["domain"] == "sales"

    ask_res = sdk.ask("各大区成交额", session_id="sdk-s1")
    assert ask_res["ok"] is True
    assert len(ask_res["snapshot"]["doc_citations"]) >= 1

    why_res = sdk.investigate_why({
        "dataset": "sales_order",
        "metric": "gmv",
        "base_period": {"start": "2026-01-01", "end": "2026-02-28"},
        "current_period": {"start": "2026-03-01", "end": "2026-04-30"},
    })
    assert why_res["all_claims_verified"] is True
    assert why_res["overall"]["delta"] == 4700.0

    docs = sdk.search_docs("客单价计算口径", top_k=2)
    assert len(docs) >= 1

    # TUI command loop helpers
    out_ask, snap, stop = run_single_command(sdk, "各大区成交额", session_id="tui-1", last_snapshot=None)
    assert stop is False
    assert snap is not None
    assert "华东" in out_ask

    out_sql, _, _ = run_single_command(sdk, "/sql", session_id="tui-1", last_snapshot=snap)
    assert "SHA-256:" in out_sql

    out_docs, _, _ = run_single_command(sdk, "/docs 大客户", session_id="tui-1", last_snapshot=snap)
    assert "business_glossary.md" in out_docs

    _, _, should_quit = run_single_command(sdk, "/quit", session_id="tui-1", last_snapshot=snap)
    assert should_quit is True

    table = format_table(["region", "gmv"], [{"region": "华东", "gmv": 500}])
    assert "region" in table
    assert "华东" in table


def test_http_jdbc_datasource_adapter_via_mock_transport() -> None:
    seen_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers.get("X-Noema-Token", ""))
        if request.url.path == "/v1/tables":
            return httpx.Response(200, json=["DWS_SALES_ORDER"])
        if request.url.path == "/v1/tables/DWS_SALES_ORDER":
            return httpx.Response(
                200,
                json={
                    "name": "DWS_SALES_ORDER",
                    "comment": "Oracle sales table",
                    "columns": [
                        {"name": "ORDER_ID", "data_type": "VARCHAR2", "primary_key": True},
                        {"name": "PAY_AMOUNT", "data_type": "NUMBER", "primary_key": False},
                    ],
                    "foreign_keys": [],
                },
            )
        if request.url.path == "/v1/query":
            body = json.loads(request.content.decode("utf-8"))
            assert "SELECT" in body["sql"]
            return httpx.Response(200, json={"columns": ["REGION", "GMV"], "rows": [{"REGION": "华东", "GMV": 100}]})
        return httpx.Response(404)

    adapter = HttpJdbcDatasourceAdapter(
        "http://127.0.0.1:18900",
        dialect="postgres",
        api_token="sidecar-secret",
        transport=httpx.MockTransport(handler),
    )
    assert adapter.list_tables() == ["DWS_SALES_ORDER"]
    schema = adapter.inspect_table("DWS_SALES_ORDER")
    assert schema.name == "DWS_SALES_ORDER"
    assert schema.columns[0].primary_key is True
    cols, rows = adapter.execute_read_only("SELECT REGION, GMV FROM DWS_SALES_ORDER")
    assert cols == ["REGION", "GMV"]
    assert rows == [{"REGION": "华东", "GMV": 100}]
    assert all(tok == "sidecar-secret" for tok in seen_headers)
