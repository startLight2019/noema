"""Live integration tests against real PostgreSQL and MySQL instances when env URLs are set."""

from __future__ import annotations

import os
from datetime import date

import pytest

from noema.adapters.datasources import SqlAlchemyDatasourceAdapter
from noema.core import (
    ColumnMask,
    Dialect,
    QueryContract,
    RowPolicy,
    TimeRange,
    UserContext,
    compute_snapshot_hash,
    execute_exploratory_query,
    execute_governed_query,
    profile_to_semantic_domain,
)


def _live_targets() -> list[tuple[Dialect, str]]:
    targets: list[tuple[Dialect, str]] = []
    pg_url = os.environ.get("NOEMA_TEST_PG_URL", "").strip()
    mysql_url = os.environ.get("NOEMA_TEST_MYSQL_URL", "").strip()
    if pg_url:
        targets.append(("postgres", pg_url))
    if mysql_url:
        targets.append(("mysql", mysql_url))
    return targets


LIVE_TARGETS = _live_targets()
pytestmark = pytest.mark.skipif(
    not LIVE_TARGETS,
    reason="Set NOEMA_TEST_PG_URL and/or NOEMA_TEST_MYSQL_URL to run live DB tests.",
)


@pytest.mark.parametrize(("dialect", "url"), LIVE_TARGETS)
def test_live_profile_governed_and_exploratory_rls(dialect: Dialect, url: str) -> None:
    adapter = SqlAlchemyDatasourceAdapter(url, dialect=dialect)
    try:
        tables = adapter.list_tables()
        assert "dws_sales_order" in tables

        schema = adapter.inspect_table("dws_sales_order")
        samples = {
            "dws_sales_order": {
                "region_name": adapter.sample_column_values("dws_sales_order", "region_name", limit=5)
            }
        }
        domain = profile_to_semantic_domain("live_sales", f"live_{dialect}", [schema], samples)
        ds = domain.dataset_map()["dws_sales_order"]
        assert ds.default_time_field == "order_dt"
        assert "pay_amount" in ds.metric_map()

        east_online = UserContext(
            user_id="east_online",
            roles=("ANALYST",),
            allowed_datasets=frozenset({"dws_sales_order"}),
            allow_exploratory_sql=True,
            row_policies=(
                RowPolicy(dataset="dws_sales_order", expression="region_name = '华东'"),
                RowPolicy(dataset="dws_sales_order", expression="sales_channel = '线上'"),
            ),
            column_masks=(
                ColumnMask(dataset="dws_sales_order", column="secret_cost", action="hide"),
                ColumnMask(dataset="dws_sales_order", column="phone", action="mask_phone"),
            ),
        )

        # Governed query: Q1 2026 East + Online orders are 1200 + 800 (Jan) and 2100 (Feb)
        contract = QueryContract(
            dataset="dws_sales_order",
            metrics=("pay_amount", "row_count"),
            dimensions=("region_name", "order_dt"),
            time_range=TimeRange(start=date(2026, 1, 1), end=date(2026, 3, 31)),
            time_grain="month",
            order_by=(),
        )
        res = execute_governed_query(contract, domain, east_online, adapter)
        assert res.row_count == 2
        total_amt = sum(float(r["pay_amount"]) for r in res.rows)
        total_cnt = sum(int(r["row_count"]) for r in res.rows)
        assert abs(total_amt - 4100.0) < 1e-6
        assert total_cnt == 3
        assert res.snapshot_hash == compute_snapshot_hash(list(res.columns), list(res.rows))

        # Exploratory CTE query with column masking + enforced row-level filtering
        raw_sql = (
            "WITH base AS (SELECT order_id, region_name, sales_channel, phone, secret_cost "
            "FROM dws_sales_order) "
            "SELECT order_id, region_name, phone, secret_cost FROM base ORDER BY order_id"
        )
        exp_res = execute_exploratory_query(raw_sql, domain, east_online, adapter)
        assert "secret_cost" not in exp_res.columns
        assert exp_res.row_count == 4  # ORD-1001, ORD-1002, ORD-1004, ORD-1011
        assert [r["order_id"] for r in exp_res.rows] == [
            "ORD-1001",
            "ORD-1002",
            "ORD-1004",
            "ORD-1011",
        ]
        assert all(r["phone"].startswith("138****") for r in exp_res.rows)
    finally:
        adapter.dispose()
