"""L1 deterministic gate tests: YAML semantics, dual-track sqlglot compilation, and masking."""

from datetime import date
from pathlib import Path

import pytest

from noema.core import (
    ColumnMask,
    ContractValidationError,
    FilterClause,
    OrderClause,
    PermissionDeniedError,
    QueryContract,
    RowPolicy,
    TimeRange,
    UnsafeSqlError,
    UserContext,
    apply_column_masks,
    compile_exploratory,
    compile_governed,
    compute_snapshot_hash,
    dump_semantic_domain,
    load_semantic_domain,
)

DEMO_YAML = Path(__file__).resolve().parent.parent / "examples" / "demo" / "sales_domain.yaml"


def _demo_domain():
    return load_semantic_domain(DEMO_YAML)


def _admin_user(*, allow_exploratory: bool = True) -> UserContext:
    return UserContext(
        user_id="admin",
        roles=("ADMIN",),
        allowed_datasets=None,
        allow_exploratory_sql=allow_exploratory,
    )


def _east_analyst(*, allow_exploratory: bool = False) -> UserContext:
    return UserContext(
        user_id="east_mgr",
        roles=("ANALYST",),
        allowed_datasets=frozenset({"sales_order"}),
        allow_exploratory_sql=allow_exploratory,
        row_policies=(
            RowPolicy(dataset="sales_order", expression="region_name = '华东'"),
            RowPolicy(dataset="sales_order", expression="sales_channel = '线上'"),
        ),
        column_masks=(
            ColumnMask(dataset="sales_order", column="phone", action="mask_phone"),
            ColumnMask(dataset="sales_order", column="secret_cost", action="hide"),
        ),
    )


def test_semantic_yaml_round_trip(tmp_path: Path) -> None:
    domain = _demo_domain()
    dumped = dump_semantic_domain(domain)
    reloaded_path = tmp_path / "reloaded.yaml"
    reloaded_path.write_text(dumped, encoding="utf-8")
    reloaded = load_semantic_domain(reloaded_path)
    assert reloaded == domain


@pytest.mark.parametrize("dialect", ["mysql", "postgres"])
def test_track_a_compiles_for_mysql_and_postgres(dialect: str) -> None:
    domain = _demo_domain()
    contract = QueryContract(
        dataset="sales_order",
        metrics=("gmv", "order_cnt"),
        dimensions=("region", "order_date"),
        time_range=TimeRange(start=date(2026, 1, 1), end=date(2026, 3, 31)),
        time_grain="month",
        filters=(FilterClause(field="channel", op="in", value=["线上", "线下"]),),
        order_by=(OrderClause(field="gmv", direction="desc"),),
        limit=100,
    )
    compiled = compile_governed(contract, domain, _admin_user(), dialect=dialect)  # type: ignore[arg-type]
    assert compiled.track == "governed"
    assert compiled.dialect == dialect
    assert compiled.tables == ("dws_sales_order",)
    assert "LIMIT 100" in compiled.sql
    if dialect == "mysql":
        assert "DATE_FORMAT" in compiled.sql
    else:
        assert "DATE_TRUNC" in compiled.sql


def test_track_a_fail_closed_on_unknown_fields() -> None:
    domain = _demo_domain()
    bad_metric = QueryContract(dataset="sales_order", metrics=("unknown_metric",))
    with pytest.raises(ContractValidationError):
        compile_governed(bad_metric, domain, _admin_user(), dialect="mysql")

    bad_dim = QueryContract(dataset="sales_order", metrics=("gmv",), dimensions=("unknown_dim",))
    with pytest.raises(ContractValidationError):
        compile_governed(bad_dim, domain, _admin_user(), dialect="postgres")

    bad_filter = QueryContract(
        dataset="sales_order",
        metrics=("gmv",),
        filters=(FilterClause(field="unknown_col", op="eq", value="x"),),
    )
    with pytest.raises(ContractValidationError):
        compile_governed(bad_filter, domain, _admin_user(), dialect="mysql")


def test_track_a_blocks_unauthorized_dataset() -> None:
    domain = _demo_domain()
    restricted = UserContext(
        user_id="guest",
        allowed_datasets=frozenset({"other_dataset"}),
    )
    contract = QueryContract(dataset="sales_order", metrics=("gmv",))
    with pytest.raises(PermissionDeniedError):
        compile_governed(contract, domain, restricted, dialect="mysql")


def test_track_a_injects_merged_row_policies() -> None:
    domain = _demo_domain()
    contract = QueryContract(dataset="sales_order", metrics=("gmv",), dimensions=("region",))
    compiled = compile_governed(contract, domain, _east_analyst(), dialect="postgres")
    assert len(compiled.applied_row_policies) == 2
    assert "region_name = '华东'" in compiled.sql
    assert "sales_channel = '线上'" in compiled.sql
    assert "AS dws_sales_order" in compiled.sql


def test_track_b_disabled_by_default_user_context() -> None:
    domain = _demo_domain()
    with pytest.raises(PermissionDeniedError):
        compile_exploratory(
            "SELECT region_name, SUM(pay_amount) FROM dws_sales_order GROUP BY 1",
            domain,
            _east_analyst(allow_exploratory=False),
            dialect="mysql",
        )


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "DELETE FROM dws_sales_order",
        "DROP TABLE dws_sales_order",
        "SELECT 1 FROM dws_sales_order; DROP TABLE dws_sales_order",
        "SELECT SLEEP(5) FROM dws_sales_order",
        "SELECT pg_read_file('/etc/passwd') FROM dws_sales_order",
    ],
)
def test_track_b_blocks_write_multi_statement_and_dangerous_functions(malicious_sql: str) -> None:
    domain = _demo_domain()
    with pytest.raises(UnsafeSqlError):
        compile_exploratory(malicious_sql, domain, _admin_user(), dialect="postgres")


def test_track_b_blocks_unknown_or_unauthorized_tables() -> None:
    domain = _demo_domain()
    with pytest.raises(PermissionDeniedError):
        compile_exploratory(
            "SELECT * FROM secret_payroll",
            domain,
            _admin_user(),
            dialect="mysql",
        )

    no_dataset_user = UserContext(
        user_id="limited",
        allowed_datasets=frozenset({"other_dataset"}),
        allow_exploratory_sql=True,
    )
    with pytest.raises(PermissionDeniedError):
        compile_exploratory(
            "SELECT * FROM dws_sales_order",
            domain,
            no_dataset_user,
            dialect="postgres",
        )


@pytest.mark.parametrize(
    ("raw_sql", "expected_alias"),
    [
        ("SELECT region_name, SUM(pay_amount) FROM dws_sales_order GROUP BY 1", "AS dws_sales_order"),
        (
            "SELECT o.region_name, SUM(o.pay_amount) FROM dws_sales_order o GROUP BY 1",
            "AS o",
        ),
        (
            "WITH s AS (SELECT * FROM dws_sales_order) SELECT region_name, COUNT(*) FROM s GROUP BY 1",
            "AS dws_sales_order",
        ),
    ],
)
def test_track_b_wraps_base_tables_with_rls_without_breaking_cte_or_alias(
    raw_sql: str, expected_alias: str
) -> None:
    domain = _demo_domain()
    user = _east_analyst(allow_exploratory=True)
    compiled = compile_exploratory(raw_sql, domain, user, dialect="postgres")
    assert compiled.track == "exploratory"
    assert compiled.tables == ("dws_sales_order",)
    assert expected_alias in compiled.sql
    assert "region_name = '华东'" in compiled.sql
    assert "sales_channel = '线上'" in compiled.sql
    assert "(SELECT * FROM s WHERE" not in compiled.sql


def test_track_b_enforces_and_clamps_limit() -> None:
    domain = _demo_domain()
    user = _admin_user()
    no_limit = compile_exploratory(
        "SELECT * FROM dws_sales_order", domain, user, dialect="mysql", max_limit=200
    )
    assert "LIMIT 200" in no_limit.sql

    huge_limit = compile_exploratory(
        "SELECT * FROM dws_sales_order LIMIT 999999", domain, user, dialect="mysql", max_limit=200
    )
    assert "LIMIT 200" in huge_limit.sql
    assert "999999" not in huge_limit.sql


def test_column_masking_actions() -> None:
    masks = [
        ColumnMask(dataset="sales_order", column="secret_cost", action="hide"),
        ColumnMask(dataset="sales_order", column="phone", action="mask_phone"),
        ColumnMask(dataset="sales_order", column="id_card", action="mask_id"),
        ColumnMask(dataset="sales_order", column="email", action="hash"),
    ]
    cols = ["order_id", "secret_cost", "phone", "id_card", "email"]
    rows = [
        {
            "order_id": "ORD-1",
            "secret_cost": 99.5,
            "phone": "13812345678",
            "id_card": "110101199001011234",
            "email": "alice@example.com",
        }
    ]
    vis_cols, masked_rows = apply_column_masks(cols, rows, masks)
    assert vis_cols == ["order_id", "phone", "id_card", "email"]
    assert "secret_cost" not in masked_rows[0]
    assert masked_rows[0]["phone"] == "138****5678"
    assert masked_rows[0]["id_card"] == "110************234"
    assert len(masked_rows[0]["email"]) == 16
    assert masked_rows[0]["email"] != "alice@example.com"


def test_snapshot_hash_is_deterministic_and_sensitive() -> None:
    cols = ["region", "gmv"]
    rows_a = [{"region": "华东", "gmv": 100.0}]
    rows_b = [{"region": "华东", "gmv": 100.0}]
    rows_c = [{"region": "华东", "gmv": 101.0}]
    assert compute_snapshot_hash(cols, rows_a) == compute_snapshot_hash(cols, rows_b)
    assert compute_snapshot_hash(cols, rows_a) != compute_snapshot_hash(cols, rows_c)
