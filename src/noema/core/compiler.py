"""Deterministic dual-track SQL compiler powered by sqlglot."""

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.models import (
    CompiledQuery,
    Dialect,
    DimensionDef,
    FilterClause,
    QueryContract,
    SemanticDataset,
    SemanticDomain,
    TimeGrain,
    UserContext,
)
from noema.core.sql_guard import apply_security_and_limit, assert_read_only_select

__all__ = ["assert_read_only_select", "compile_exploratory", "compile_governed"]


def _dimension_expr(dim: DimensionDef, time_grain: TimeGrain | None, dialect: Dialect) -> exp.Expression:
    col = exp.column(dim.column)
    if not time_grain or dim.type not in ("date", "datetime"):
        return col
    if dialect == "postgres":
        return exp.Anonymous(
            this="DATE_TRUNC",
            expressions=[exp.Literal.string(time_grain), col],
        )
    if time_grain == "quarter":
        return exp.Concat(
            expressions=[
                exp.Anonymous(this="YEAR", expressions=[col]),
                exp.Literal.string("-Q"),
                exp.Anonymous(this="QUARTER", expressions=[col]),
            ]
        )
    fmt_map: dict[TimeGrain, str] = {
        "day": "%Y-%m-%d",
        "week": "%x-W%v",
        "month": "%Y-%m-01",
        "year": "%Y-01-01",
    }
    return exp.Anonymous(this="DATE_FORMAT", expressions=[col, exp.Literal.string(fmt_map[time_grain])])


def _filter_expr(clause: FilterClause, dataset: SemanticDataset) -> exp.Expression:
    dim = dataset.dimension_map().get(clause.field)
    if dim is None:
        raise ContractValidationError(f"Unknown filter dimension: {clause.field}")
    col = exp.column(dim.column)
    val = clause.value
    if clause.op == "in":
        if not isinstance(val, (list, tuple)) or not val:
            raise ContractValidationError(f"'in' filter on {clause.field} requires a non-empty list.")
        return exp.In(this=col, expressions=[exp.convert(item) for item in val])
    if clause.op == "like":
        return col.like(exp.Literal.string(str(val)))
    op_map = {
        "eq": col.eq,
        "neq": col.neq,
        "gt": lambda v: col > v,
        "gte": lambda v: col >= v,
        "lt": lambda v: col < v,
        "lte": lambda v: col <= v,
    }
    return op_map[clause.op](exp.convert(val))


def compile_governed(
    contract: QueryContract,
    domain: SemanticDomain,
    user_context: UserContext,
    dialect: Dialect,
) -> CompiledQuery:
    """Compile a validated QueryContract into a dialect-specific, RLS-enforced SQL query."""
    dataset = domain.dataset_map().get(contract.dataset)
    if dataset is None:
        raise ContractValidationError(f"Unknown dataset: {contract.dataset}")
    if user_context.allowed_datasets is not None and dataset.name not in user_context.allowed_datasets:
        raise PermissionDeniedError(f"Access denied to dataset: {dataset.name}")

    dims = dataset.dimension_map()
    metrics = dataset.metric_map()
    select_exprs: list[exp.Expression] = []
    group_exprs: list[exp.Expression] = []

    for dim_name in contract.dimensions:
        dim = dims.get(dim_name)
        if dim is None:
            raise ContractValidationError(f"Unknown dimension {dim_name!r} in dataset {dataset.name}")
        expr = _dimension_expr(dim, contract.time_grain, dialect)
        select_exprs.append(expr.as_(dim.name))
        group_exprs.append(expr.copy())

    for metric_name in contract.metrics:
        metric = metrics.get(metric_name)
        if metric is None:
            raise ContractValidationError(f"Unknown metric {metric_name!r} in dataset {dataset.name}")
        try:
            metric_ast = sqlglot.parse_one(metric.expression, read=dialect)
        except ParseError as exc:
            raise ContractValidationError(f"Invalid metric expression {metric.name}: {exc}") from exc
        select_exprs.append(metric_ast.as_(metric.name))

    query = exp.select(*select_exprs).from_(exp.to_table(dataset.table))
    if contract.time_range is not None:
        time_field = contract.time_range.field or dataset.default_time_field
        if not time_field or time_field not in dims:
            raise ContractValidationError("Valid time field is required when time_range is provided.")
        time_col = exp.column(dims[time_field].column)
        query = query.where(time_col >= exp.Literal.string(contract.time_range.start.isoformat()))
        query = query.where(time_col <= exp.Literal.string(contract.time_range.end.isoformat()))

    for clause in contract.filters:
        query = query.where(_filter_expr(clause, dataset))
    if group_exprs:
        query = query.group_by(*group_exprs)

    valid_sort_fields = set(contract.dimensions) | set(contract.metrics)
    for order in contract.order_by:
        if order.field not in valid_sort_fields:
            raise ContractValidationError(f"Order field {order.field!r} must be in selected fields.")
        col_ref = exp.column(order.field)
        query = query.order_by(col_ref.desc() if order.direction == "desc" else col_ref.asc())

    secured, tables, policies, masks = apply_security_and_limit(
        query, domain, user_context, dialect, contract.limit
    )
    return CompiledQuery(
        track="governed",
        dialect=dialect,
        sql=secured.sql(dialect=dialect),
        tables=tables,
        applied_row_policies=policies,
        column_masks=masks,
    )


def compile_exploratory(
    raw_sql: str,
    domain: SemanticDomain,
    user_context: UserContext,
    dialect: Dialect,
    max_limit: int = 5000,
) -> CompiledQuery:
    """Validate raw exploratory SQL and enforce table whitelist + AST RLS wrapping."""
    if not user_context.allow_exploratory_sql:
        raise PermissionDeniedError("Exploratory SQL track is disabled for this user.")
    tree = assert_read_only_select(raw_sql, dialect)
    secured, tables, policies, masks = apply_security_and_limit(
        tree, domain, user_context, dialect, max_limit
    )
    return CompiledQuery(
        track="exploratory",
        dialect=dialect,
        sql=secured.sql(dialect=dialect),
        tables=tables,
        applied_row_policies=policies,
        column_masks=masks,
    )
