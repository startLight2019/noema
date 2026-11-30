"""Idempotent demo/test database seeder for MySQL and PostgreSQL."""

from __future__ import annotations

import argparse
from datetime import date

from sqlalchemy import (
    Column,
    Date,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    delete,
)

DEMO_ROWS = [
    {
        "order_id": "ORD-1001",
        "order_dt": date(2026, 1, 10),
        "region_name": "华东",
        "sales_channel": "线上",
        "pay_amount": 1200.00,
        "phone": "13811112222",
        "secret_cost": 700.00,
    },
    {
        "order_id": "ORD-1002",
        "order_dt": date(2026, 1, 15),
        "region_name": "华东",
        "sales_channel": "线上",
        "pay_amount": 800.00,
        "phone": "13811113333",
        "secret_cost": 450.00,
    },
    {
        "order_id": "ORD-1003",
        "order_dt": date(2026, 1, 20),
        "region_name": "华东",
        "sales_channel": "线下",
        "pay_amount": 1500.00,
        "phone": "13811114444",
        "secret_cost": 900.00,
    },
    {
        "order_id": "ORD-1004",
        "order_dt": date(2026, 2, 5),
        "region_name": "华东",
        "sales_channel": "线上",
        "pay_amount": 2100.00,
        "phone": "13811115555",
        "secret_cost": 1200.00,
    },
    {
        "order_id": "ORD-1005",
        "order_dt": date(2026, 2, 12),
        "region_name": "华北",
        "sales_channel": "线上",
        "pay_amount": 950.00,
        "phone": "13922221111",
        "secret_cost": 500.00,
    },
    {
        "order_id": "ORD-1006",
        "order_dt": date(2026, 2, 18),
        "region_name": "华北",
        "sales_channel": "线下",
        "pay_amount": 1350.00,
        "phone": "13922223333",
        "secret_cost": 800.00,
    },
    {
        "order_id": "ORD-1007",
        "order_dt": date(2026, 3, 2),
        "region_name": "华南",
        "sales_channel": "线上",
        "pay_amount": 1800.00,
        "phone": "13733331111",
        "secret_cost": 1000.00,
    },
    {
        "order_id": "ORD-1008",
        "order_dt": date(2026, 3, 9),
        "region_name": "华南",
        "sales_channel": "大客户",
        "pay_amount": 3200.00,
        "phone": "13733332222",
        "secret_cost": 1800.00,
    },
    {
        "order_id": "ORD-1009",
        "order_dt": date(2026, 3, 14),
        "region_name": "西南",
        "sales_channel": "线上",
        "pay_amount": 600.00,
        "phone": "13644441111",
        "secret_cost": 350.00,
    },
    {
        "order_id": "ORD-1010",
        "order_dt": date(2026, 3, 22),
        "region_name": "华东",
        "sales_channel": "大客户",
        "pay_amount": 4000.00,
        "phone": "13811116666",
        "secret_cost": 2300.00,
    },
    {
        "order_id": "ORD-1011",
        "order_dt": date(2026, 4, 1),
        "region_name": "华东",
        "sales_channel": "线上",
        "pay_amount": 500.00,
        "phone": "13811117777",
        "secret_cost": 280.00,
    },
    {
        "order_id": "ORD-1012",
        "order_dt": date(2026, 4, 8),
        "region_name": "华北",
        "sales_channel": "大客户",
        "pay_amount": 2500.00,
        "phone": "13922224444",
        "secret_cost": 1400.00,
    },
]


def seed_demo_database(url: str) -> int:
    """Create dws_sales_order if absent and replace demo rows idempotently."""
    engine = create_engine(url, future=True)
    metadata = MetaData()
    sales_table = Table(
        "dws_sales_order",
        metadata,
        Column("order_id", String(32), primary_key=True),
        Column("order_dt", Date, nullable=False),
        Column("region_name", String(32), nullable=False),
        Column("sales_channel", String(32), nullable=False),
        Column("pay_amount", Numeric(12, 2), nullable=False),
        Column("phone", String(32), nullable=False),
        Column("secret_cost", Numeric(12, 2), nullable=False),
    )
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(delete(sales_table))
        conn.execute(sales_table.insert(), DEMO_ROWS)
    engine.dispose()
    return len(DEMO_ROWS)


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed synthetic Noema demo table.")
    parser.add_argument("--url", required=True, help="SQLAlchemy connection URL")
    args = parser.parse_args()
    count = seed_demo_database(args.url)
    print(f"Seeded {count} rows into dws_sales_order.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
