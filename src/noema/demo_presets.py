"""Domain-aware knowledge assets, glossary discovery, and Pulse rule presets."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from noema.core import (
    GoldenExample,
    InMemoryKnowledgeStore,
    PulseRule,
    QueryContract,
    SemanticDomain,
    TimeRange,
    TrustedAsset,
)


def resolve_glossary_files(domain_path: Path, default_glossary: Path) -> list[Path]:
    """Discover business_glossary.md colocated with domain YAML or fallback to default."""
    candidate = domain_path.parent / "business_glossary.md"
    if candidate.exists():
        return [candidate]
    return [default_glossary] if default_glossary.exists() else []


def build_default_knowledge(domain: SemanticDomain) -> InMemoryKnowledgeStore:
    """Build domain-appropriate trusted assets and few-shot golden examples."""
    datasets = domain.dataset_map()
    if "sale_detail" in datasets:
        assets = (
            TrustedAsset(
                id="fresh-region-overview",
                title="各大区销售额与毛利总览",
                trigger_phrases=("各大区销售额与毛利总览", "各大区销售额", "各区域销售毛利"),
                contract=QueryContract(
                    dataset="sale_detail",
                    metrics=("sale_amt", "profit", "gross_margin_rate"),
                    dimensions=("region",),
                ),
                description="官方认证 B2B 生鲜各大区含税销售额、毛利额与毛利率看板口径",
            ),
            TrustedAsset(
                id="fresh-monthly-2026",
                title="2026年月度含税销售额与毛利率趋势",
                trigger_phrases=("按月看2026年含税销售额和毛利率趋势", "2026年月度销售额趋势"),
                contract=QueryContract(
                    dataset="sale_detail",
                    metrics=("sale_amt", "gross_margin_rate"),
                    dimensions=("sales_date",),
                    time_range=TimeRange(start=date(2026, 1, 1), end=date(2026, 12, 31)),
                    time_grain="month",
                ),
                description="按自然月统计 2026 年平台总含税销售额与加权毛利率",
            ),
            TrustedAsset(
                id="fresh-category-overview",
                title="各商品大类销售额与毛利率",
                trigger_phrases=("各商品大类的销售额和毛利率", "各品类销售额与毛利率"),
                contract=QueryContract(
                    dataset="sale_detail",
                    metrics=("sale_amt", "profit", "gross_margin_rate"),
                    dimensions=("category_large",),
                ),
                description="肉禽/干货/加工品/水产/蔬菜/蛋奶六大类核心业绩分布",
            ),
        )
        examples = (
            GoldenExample(
                question="各业务类型的含税销售额和订单数是多少",
                contract=QueryContract(
                    dataset="sale_detail",
                    metrics=("sale_amt", "order_cnt"),
                    dimensions=("business_type",),
                ),
            ),
            GoldenExample(
                question="四川和广东各城市的含税销售额与毛利率",
                contract=QueryContract(
                    dataset="sale_detail",
                    metrics=("sale_amt", "gross_margin_rate"),
                    dimensions=("city",),
                ),
            ),
            GoldenExample(
                question="各部类的含税销售额和单均销售额对比",
                contract=QueryContract(
                    dataset="sale_detail",
                    metrics=("sale_amt", "avg_order_amt"),
                    dimensions=("division",),
                ),
            ),
        )
        return InMemoryKnowledgeStore(trusted_assets=assets, golden_examples=examples)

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
    """Return a default Pulse anomaly monitoring rule matching the active domain."""
    datasets = domain.dataset_map()
    if "sale_detail" in datasets:
        return PulseRule(
            id="pulse-fresh-mom",
            name="含税销售额月度环比异动监控",
            dataset="sale_detail",
            metric="sale_amt",
            base_period=TimeRange(start=date(2026, 9, 1), end=date(2026, 9, 30)),
            current_period=TimeRange(start=date(2026, 10, 1), end=date(2026, 10, 31)),
            threshold_pct=0.15,
            direction="any",
        )
    if "sales_order" in datasets:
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
