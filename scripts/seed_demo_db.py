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

from noema.demo_presets import DEMO_SALES_ROWS

DEMO_ROWS = [
    {
        "order_id": oid,
        "order_dt": date.fromisoformat(dt_str),
        "region_name": region,
        "sales_channel": channel,
        "pay_amount": amount,
        "phone": phone,
        "secret_cost": cost,
    }
    for oid, dt_str, region, channel, amount, phone, cost in DEMO_SALES_ROWS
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
