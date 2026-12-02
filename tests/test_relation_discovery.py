"""Tests for autonomous full-DB table relation discovery, hallucination guard, and JOIN modeling."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.agent.relation_analyzer import analyze_table_relations
from noema.api.app import create_app
from noema.core.compiler import compile_governed
from noema.core.models import (
    QueryContract,
    UserContext,
)
from noema.core.profiler import ColumnSchema, TableSchema, profile_to_semantic_domain
from noema.core.relation_discovery import apply_confirmed_relations, discover_candidate_relations


class _MockRelationLlm:
    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        assert "表清单" in system_prompt
        assert "orders" in user_prompt
        return {
            "summary": "订单明细表与 SKU 主表通过商品编码隐式关联。",
            "relations": [
                {
                    "source_table": "orders",
                    "source_column": "goods_code",
                    "target_table": "dim_sku",
                    "target_column": "sku_no",
                    "join_type": "LEFT",
                    "confidence": 0.92,
                    "reason": "订单商品编码关联 SKU 维表主键编号",
                },
                {
                    "source_table": "orders",
                    "source_column": "ghost_id",
                    "target_table": "non_existent_table",
                    "target_column": "id",
                    "confidence": 0.95,
                    "reason": "捏造的幽灵表",
                },
                {
                    "source_table": "orders",
                    "source_column": "bad_col",
                    "target_table": "dim_sku",
                    "target_column": "missing_col",
                    "confidence": 0.9,
                    "reason": "捏造的幽灵列",
                },
            ],
        }


class _SampleStubAdapter:
    dialect = "mysql"

    def __init__(self, schemas: dict[str, TableSchema], samples: dict[tuple[str, str], list[str]]) -> None:
        self._schemas = schemas
        self._samples = samples

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        return [], []

    def list_tables(self, schema: str | None = None) -> list[str]:
        return sorted(self._schemas.keys())

    def inspect_table(self, table_name: str, schema: str | None = None) -> TableSchema:
        return self._schemas[table_name]

    def sample_column_values(self, table_name: str, column_name: str, limit: int = 10) -> list[str]:
        return self._samples.get((table_name, column_name), [])[:limit]


def test_discover_candidate_relations_without_physical_fk() -> None:
    orders = TableSchema(
        name="dwd_orders",
        comment="订单明细表",
        columns=(
            ColumnSchema(name="id", data_type="bigint", primary_key=True),
            ColumnSchema(name="customer_code", data_type="varchar(64)", comment="客户编码"),
            ColumnSchema(name="product_id", data_type="bigint", comment="商品ID"),
            ColumnSchema(name="status", data_type="varchar(16)"),
            ColumnSchema(name="create_by", data_type="varchar(32)"),
            ColumnSchema(name="pay_amount", data_type="decimal(12,2)"),
        ),
    )
    customers = TableSchema(
        name="customers",
        comment="客户主表",
        columns=(
            ColumnSchema(name="id", data_type="bigint", primary_key=True),
            ColumnSchema(name="customer_code", data_type="varchar(64)", primary_key=False, comment="客户编码"),
            ColumnSchema(name="customer_name", data_type="varchar(64)"),
            ColumnSchema(name="status", data_type="varchar(16)"),
            ColumnSchema(name="create_by", data_type="varchar(32)"),
        ),
    )
    dim_product = TableSchema(
        name="dim_product",
        comment="商品维表",
        columns=(
            ColumnSchema(name="id", data_type="bigint", primary_key=True),
            ColumnSchema(name="sku_name", data_type="varchar(64)"),
            ColumnSchema(name="status", data_type="varchar(16)"),
            ColumnSchema(name="create_by", data_type="varchar(32)"),
        ),
    )

    rels = discover_candidate_relations([orders, customers, dim_product])
    pairs = {(r.source_table, r.source_column, r.target_table, r.target_column) for r in rels}
    assert ("dwd_orders", "product_id", "dim_product", "id") in pairs
    assert any(
        {r.source_table, r.target_table} == {"dwd_orders", "customers"}
        and r.source_column == "customer_code"
        and r.target_column == "customer_code"
        for r in rels
    )
    # Generic boilerplate columns must never become bogus JOIN candidates
    bad_cols = {r.source_column for r in rels} | {r.target_column for r in rels}
    assert "status" not in bad_cols
    assert "create_by" not in bad_cols


def test_analyze_table_relations_with_llm_and_hallucination_guard() -> None:
    orders = TableSchema(
        name="orders",
        columns=(
            ColumnSchema(name="order_id", data_type="bigint", primary_key=True),
            ColumnSchema(name="goods_code", data_type="varchar(32)"),
            ColumnSchema(name="amount", data_type="decimal(10,2)"),
        ),
    )
    dim_sku = TableSchema(
        name="dim_sku",
        columns=(
            ColumnSchema(name="sku_no", data_type="varchar(32)", primary_key=True),
            ColumnSchema(name="category", data_type="varchar(64)"),
        ),
    )
    adapter = _SampleStubAdapter(
        schemas={"orders": orders, "dim_sku": dim_sku},
        samples={
            ("orders", "goods_code"): ["SKU-1", "SKU-2", "SKU-3"],
            ("dim_sku", "sku_no"): ["SKU-1", "SKU-2", "SKU-9"],
        },
    )
    res = analyze_table_relations(
        llm=_MockRelationLlm(),
        tables=[orders, dim_sku],
        adapter=adapter,
        verify_overlap=True,
    )
    assert res["used_llm"] is True
    assert res["analyzed_table_count"] == 2
    assert len(res["relations"]) == 1
    rel = res["relations"][0]
    assert rel["source_table"] == "orders"
    assert rel["source_column"] == "goods_code"
    assert rel["target_table"] == "dim_sku"
    assert rel["target_column"] == "sku_no"
    assert rel["evidence_type"] == "llm_semantic"
    assert rel["overlap_ratio"] == 0.667


def test_studio_analyze_relations_route_and_apply_to_compiler() -> None:
    orders = TableSchema(
        name="dws_sales_order",
        columns=(
            ColumnSchema(name="order_id", data_type="varchar(32)", primary_key=True),
            ColumnSchema(name="customer_code", data_type="varchar(32)"),
            ColumnSchema(name="pay_amount", data_type="decimal(12,2)"),
        ),
    )
    dim_cust = TableSchema(
        name="dim_customer",
        columns=(
            ColumnSchema(name="customer_code", data_type="varchar(32)", primary_key=True),
            ColumnSchema(name="region_name", data_type="varchar(32)"),
        ),
    )
    schemas = {"dws_sales_order": orders, "dim_customer": dim_cust}
    adapter = _SampleStubAdapter(
        schemas=schemas,
        samples={
            ("dws_sales_order", "customer_code"): ["C01", "C02"],
            ("dim_customer", "customer_code"): ["C01", "C02", "C03"],
        },
    )
    domain = profile_to_semantic_domain("custom_retail", "mysql_db", [orders, dim_cust])
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=adapter,
    )
    client = TestClient(app)

    resp = client.post("/api/v1/studio/relations/analyze", json={"tables": []})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["analyzed_table_count"] == 2
    assert len(payload["relations"]) == 1
    assert payload["relations"][0]["overlap_ratio"] == 1.0

    merged_domain = apply_confirmed_relations(domain, payload["relations"])
    contract = QueryContract(
        dataset="dws_sales_order",
        dimensions=["dim_customer.region_name"],
        metrics=["pay_amount"],
    )
    compiled = compile_governed(
        contract,
        merged_domain,
        UserContext(user_id="admin", roles=("ADMIN",)),
        dialect="mysql",
    )
    assert "JOIN" in compiled.sql
    assert "dim_customer" in compiled.tables
    assert json.dumps(payload, ensure_ascii=False)
