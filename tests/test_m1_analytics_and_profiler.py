"""Deterministic unit tests for schema profiler and built-in analytics operators."""

from pathlib import Path

from openpyxl import load_workbook

from noema.core import (
    ColumnSchema,
    ForeignKeySchema,
    TableSchema,
    compute_additive_attribution,
    compute_period_comparison,
    compute_shares_and_ranking,
    dump_semantic_domain,
    export_rows_to_xlsx,
    load_semantic_domain,
    profile_to_semantic_domain,
)


def test_profiler_infers_dimensions_metrics_time_and_relations(tmp_path: Path) -> None:
    tables = [
        TableSchema(
            name="dws_sales_order",
            comment="销售订单汇总",
            columns=(
                ColumnSchema(name="id", data_type="BIGINT", primary_key=True),
                ColumnSchema(name="customer_id", data_type="BIGINT"),
                ColumnSchema(name="order_dt", data_type="DATE", comment="下单日期"),
                ColumnSchema(name="region_name", data_type="VARCHAR(32)", comment="大区"),
                ColumnSchema(name="pay_amount", data_type="DECIMAL(12,2)", comment="成交额"),
            ),
            foreign_keys=(
                ForeignKeySchema(
                    column="customer_id",
                    referred_table="dim_customer",
                    referred_column="id",
                ),
            ),
        ),
        TableSchema(
            name="dim_customer",
            comment="客户维表",
            columns=(
                ColumnSchema(name="id", data_type="BIGINT", primary_key=True),
                ColumnSchema(name="customer_tier", data_type="VARCHAR(16)"),
            ),
        ),
    ]
    samples = {"dws_sales_order": {"region_name": ["华东", "华北"]}}
    domain = profile_to_semantic_domain("sales", "demo_pg", tables, samples)

    sales_ds = domain.dataset_map()["dws_sales_order"]
    assert sales_ds.default_time_field == "order_dt"
    assert "region_name" in sales_ds.dimension_map()
    assert sales_ds.dimension_map()["region_name"].sample_values == ("华东", "华北")
    assert "pay_amount" in sales_ds.metric_map()
    assert "row_count" in sales_ds.metric_map()
    assert "id" not in sales_ds.metric_map()
    assert "customer_id" not in sales_ds.metric_map()
    assert sales_ds.relations[0].target == "dim_customer"

    yaml_path = tmp_path / "profiled.yaml"
    yaml_path.write_text(dump_semantic_domain(domain), encoding="utf-8")
    assert load_semantic_domain(yaml_path) == domain


def test_period_comparison_handles_growth_decline_and_zero_base() -> None:
    up = compute_period_comparison(150.0, 100.0)
    assert up.delta == 50.0
    assert up.pct_change == 0.5
    assert up.direction == "increase"

    down = compute_period_comparison(80.0, 100.0)
    assert down.delta == -20.0
    assert down.pct_change == -0.2
    assert down.direction == "decrease"

    zero_base = compute_period_comparison(42.0, 0.0)
    assert zero_base.delta == 42.0
    assert zero_base.pct_change is None


def test_shares_and_ranking_computes_order_and_cumulative_share() -> None:
    rows = [
        {"region": "华北", "gmv": 300.0},
        {"region": "华东", "gmv": 500.0},
        {"region": "华南", "gmv": 200.0},
    ]
    ranked = compute_shares_and_ranking(rows, "region", "gmv", top_n=2)
    assert len(ranked) == 2
    assert ranked[0].group == "华东"
    assert ranked[0].rank == 1
    assert abs(ranked[0].share - 0.5) < 1e-9
    assert ranked[1].group == "华北"
    assert abs(ranked[1].cumulative_share - 0.8) < 1e-9


def test_additive_attribution_reconciles_total_delta() -> None:
    rows = [
        {"region": "华东", "prev_gmv": 1000.0, "curr_gmv": 1300.0},
        {"region": "华北", "prev_gmv": 800.0, "curr_gmv": 700.0},
        {"region": "华南", "prev_gmv": 500.0, "curr_gmv": 500.0},
    ]
    result = compute_additive_attribution(rows, "region", "prev_gmv", "curr_gmv")
    assert result.total_base == 2300.0
    assert result.total_current == 2500.0
    assert result.total_delta == 200.0
    assert abs(sum(r.delta for r in result.rows) - result.total_delta) < 1e-6
    assert result.rows[0].group == "华东"
    assert result.rows[0].direction == "increase"
    assert result.rows[1].direction == "decrease"
    assert result.rows[2].direction == "flat"


def test_export_rows_to_xlsx_writes_readable_workbook(tmp_path: Path) -> None:
    out_file = tmp_path / "reports" / "sales.xlsx"
    cols = ["region", "gmv"]
    rows = [{"region": "华东", "gmv": 1200.5}, {"region": "华北", "gmv": 800.0}]
    saved = export_rows_to_xlsx(cols, rows, out_file, title="Sales Summary")
    assert saved.exists()

    wb = load_workbook(saved)
    ws = wb.active
    assert ws.title == "Sales Summary"
    assert ws.freeze_panes == "A2"
    assert [cell.value for cell in ws[1]] == ["region", "gmv"]
    assert ws[1][0].font.bold is True
    assert [cell.value for cell in ws[2]] == ["华东", 1200.5]
