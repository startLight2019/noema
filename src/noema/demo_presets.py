"""Demo sales dataset presets, zero-config SQLite demo adapter, and knowledge defaults."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from noema.core import (
    Dialect,
    GoldenExample,
    InMemoryKnowledgeStore,
    PulseRule,
    QueryContract,
    SemanticDomain,
    TimeRange,
    TrustedAsset,
)

DEMO_SALES_ROWS: tuple[tuple[str, str, str, str, float, str, float], ...] = (
    ("ORD-1001", "2026-01-10", "华东", "线上", 1200.00, "13811112222", 700.00),
    ("ORD-1002", "2026-01-15", "华东", "线上", 800.00, "13811113333", 450.00),
    ("ORD-1003", "2026-01-20", "华东", "线下", 1500.00, "13811114444", 900.00),
    ("ORD-1004", "2026-02-05", "华东", "线上", 2100.00, "13811115555", 1200.00),
    ("ORD-1005", "2026-02-12", "华北", "线上", 950.00, "13922221111", 500.00),
    ("ORD-1006", "2026-02-18", "华北", "线下", 1350.00, "13922223333", 800.00),
    ("ORD-1007", "2026-03-02", "华南", "线上", 1800.00, "13733331111", 1000.00),
    ("ORD-1008", "2026-03-09", "华南", "大客户", 3200.00, "13733332222", 1800.00),
    ("ORD-1009", "2026-03-14", "西南", "线上", 600.00, "13644441111", 350.00),
    ("ORD-1010", "2026-03-22", "华东", "大客户", 4000.00, "13811116666", 2300.00),
    ("ORD-1011", "2026-04-01", "华东", "线上", 500.00, "13811117777", 280.00),
    ("ORD-1012", "2026-04-08", "华北", "大客户", 2500.00, "13922224444", 1400.00),
)


def _sqlite_date_trunc(grain: str, raw_date: str | None) -> str | None:
    if not raw_date:
        return None
    d = date.fromisoformat(str(raw_date)[:10])
    if grain == "year":
        return f"{d.year:04d}-01-01"
    if grain == "quarter":
        q_month = ((d.month - 1) // 3) * 3 + 1
        return f"{d.year:04d}-{q_month:02d}-01"
    if grain == "month":
        return f"{d.year:04d}-{d.month:02d}-01"
    return d.isoformat()


class SqliteDemoAdapter:
    """Zero-config SQLite demo adapter implementing ReadOnlyExecutor."""

    dialect: Dialect = "postgres"
    is_configured: bool = True

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dws_sales_order (
                    order_id TEXT PRIMARY KEY,
                    order_dt TEXT NOT NULL,
                    region_name TEXT NOT NULL,
                    sales_channel TEXT NOT NULL,
                    pay_amount REAL NOT NULL,
                    phone TEXT NOT NULL,
                    secret_cost REAL NOT NULL
                )
                """
            )
            conn.execute("DELETE FROM dws_sales_order")
            conn.executemany(
                "INSERT INTO dws_sales_order VALUES (?, ?, ?, ?, ?, ?, ?)",
                DEMO_SALES_ROWS,
            )
            conn.commit()

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
            conn.create_function("DATE_TRUNC", 2, _sqlite_date_trunc)
            cur = conn.execute(sql)
            cols = [desc[0] for desc in cur.description or ()]
            rows = [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]
            return cols, rows


def resolve_glossary_files(domain_path: Path, default_glossary: Path | None = None) -> list[Path]:
    """Discover business_glossary.md colocated with domain YAML or optional fallback."""
    candidate = domain_path.parent / "business_glossary.md"
    if candidate.exists():
        return [candidate]
    return [default_glossary] if default_glossary is not None and default_glossary.exists() else []


def build_default_knowledge(domain: SemanticDomain) -> InMemoryKnowledgeStore:
    """Build domain-appropriate trusted assets and few-shot golden examples."""
    if not domain.datasets:
        return InMemoryKnowledgeStore()

    datasets = domain.dataset_map()
    if "sales_order" in datasets:
        assets = (
            TrustedAsset(
                id="asset-region-gmv",
                title="各大区成交额与订单量总览",
                trigger_phrases=("各大区成交额", "查看各大区成交额", "各区域销售额"),
                contract=QueryContract(
                    dataset="sales_order",
                    metrics=("gmv", "order_cnt"),
                    dimensions=("region",),
                ),
                description="官方认证大区维度核心指标看板口径",
            ),
            TrustedAsset(
                id="asset-monthly-trend",
                title="月度成交额趋势",
                trigger_phrases=("月度成交额趋势", "每月销售额趋势"),
                contract=QueryContract(
                    dataset="sales_order",
                    metrics=("gmv", "order_cnt"),
                    dimensions=("order_date",),
                    time_grain="month",
                ),
                description="按自然月聚合平台总 GMV 与单量",
            ),
        )
        examples = (
            GoldenExample(
                question="各渠道的成交额和客单价是多少",
                contract=QueryContract(
                    dataset="sales_order",
                    metrics=("gmv", "avg_order_value"),
                    dimensions=("channel",),
                ),
            ),
            GoldenExample(
                question="华东区各渠道成交额排名",
                contract=QueryContract(
                    dataset="sales_order",
                    metrics=("gmv",),
                    dimensions=("channel",),
                ),
            ),
        )
        return InMemoryKnowledgeStore(trusted_assets=assets, golden_examples=examples)

    ds = domain.datasets[0]
    if not ds.metrics or not ds.dimensions:
        return InMemoryKnowledgeStore()
    first_metric = ds.metrics[0].name
    first_dim = ds.dimensions[0].name
    return InMemoryKnowledgeStore(
        trusted_assets=(
            TrustedAsset(
                id=f"asset-{ds.name}-overview",
                title=f"{ds.name} 核心指标总览",
                trigger_phrases=(f"{ds.name}总览",),
                contract=QueryContract(dataset=ds.name, metrics=(first_metric,), dimensions=(first_dim,)),
            ),
        ),
        golden_examples=(),
    )


def default_pulse_rule(domain: SemanticDomain) -> PulseRule | None:
    """Return a default Pulse anomaly monitoring rule for the sales demo domain only."""
    if "sales_order" in domain.dataset_map():
        return PulseRule(
            id="pulse-gmv-bimonth",
            name="成交额双月波动监控",
            dataset="sales_order",
            metric="gmv",
            base_period=TimeRange(start=date(2026, 1, 1), end=date(2026, 2, 28)),
            current_period=TimeRange(start=date(2026, 3, 1), end=date(2026, 4, 30)),
            threshold_pct=0.20,
            direction="any",
        )
    return None
