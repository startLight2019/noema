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
from noema.core.sql_guard import (
    apply_security_and_limit,
    assert_read_only_select,
    assert_safe_functions,
)

__all__ = ["assert_read_only_select", "compile_exploratory", "compile_governed"]


def _col_ref(dim: DimensionDef, table_name: str | None) -> exp.Column:
    return exp.column(dim.column, table=table_name) if table_name else exp.column(dim.column)


def _dimension_expr(
    dim: DimensionDef,
    time_grain: TimeGrain | None,
    dialect: Dialect,
    table_name: str | None = None,
) -> exp.Expression:
    col = _col_ref(dim, table_name)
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


def _filter_expr(
    clause: FilterClause,
    dim: DimensionDef,
    table_name: str | None = None,
) -> exp.Expression:
    col = _col_ref(dim, table_name)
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


def _resolve_field(
    field_name: str,
    dataset: SemanticDataset,
    domain: SemanticDomain,
    user_context: UserContext,
) -> tuple[str | None, DimensionDef, SemanticDataset]:
    if "." not in field_name:
        dim = dataset.dimension_map().get(field_name)
        if dim is None:
            raise ContractValidationError(f"Unknown dimension {field_name!r} in dataset {dataset.name}")
        return None, dim, dataset

    rel_target, remote_dim_name = field_name.split(".", 1)
    rel = next((r for r in dataset.relations if r.target == rel_target), None)
    if rel is None:
        raise ContractValidationError(
            f"Undeclared relation {rel_target!r} on dataset {dataset.name}"
        )
    target_ds = domain.dataset_map().get(rel.target)
    if target_ds is None:
        raise ContractValidationError(f"Unknown related dataset: {rel.target}")
    if user_context.allowed_datasets is not None and target_ds.name not in user_context.allowed_datasets:
        raise PermissionDeniedError(f"Access denied to related dataset: {target_ds.name}")
    dim = target_ds.dimension_map().get(remote_dim_name)
    if dim is None:
        raise ContractValidationError(
            f"Unknown dimension {remote_dim_name!r} in related dataset {target_ds.name}"
        )
    return rel.target, dim, target_ds


def _parse_join_on(on_sql: str, dialect: Dialect) -> exp.Expression:
    try:
        stmt = sqlglot.parse_one(f"SELECT 1 FROM a JOIN b ON {on_sql}", read=dialect)
    except ParseError as exc:
        raise ContractValidationError(f"Invalid relation ON clause {on_sql!r}: {exc}") from exc
    join_node = stmt.find(exp.Join)
    on_expr = join_node.args.get("on") if join_node is not None else None
    if on_expr is None:
        raise ContractValidationError(f"Empty relation ON clause: {on_sql!r}")
    assert_safe_functions(on_expr)
    return on_expr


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
    resolved_dims = [
        (raw_name, *_resolve_field(raw_name, dataset, domain, user_context))
        for raw_name in contract.dimensions
    ]
    resolved_filters = [
        (clause, *_resolve_field(clause.field, dataset, domain, user_context))
        for clause in contract.filters
    ]
    needed_targets: list[str] = []
    for _, rel_target, _, _ in [*resolved_dims, *resolved_filters]:
        if rel_target and rel_target not in needed_targets:
            needed_targets.append(rel_target)

    qualify = bool(needed_targets)
    select_exprs: list[exp.Expression] = []
    group_exprs: list[exp.Expression] = []
    alias_map: dict[str, str] = {}

    for raw_name, rel_target, dim, target_ds in resolved_dims:
        out_alias = f"{rel_target}__{dim.name}" if rel_target else dim.name
        alias_map[raw_name] = out_alias
        alias_map[out_alias] = out_alias
        tbl = target_ds.table if qualify else None
        expr = _dimension_expr(dim, contract.time_grain, dialect, tbl)
        select_exprs.append(expr.as_(out_alias))
        group_exprs.append(expr.copy())

    for metric_name in contract.metrics:
        metric = metrics.get(metric_name)
        if metric is None:
            raise ContractValidationError(f"Unknown metric {metric_name!r} in dataset {dataset.name}")
        try:
            metric_ast = sqlglot.parse_one(metric.expression, read=dialect)
        except ParseError as exc:
            raise ContractValidationError(f"Invalid metric expression {metric.name}: {exc}") from exc
        if qualify:
            for col_node in metric_ast.find_all(exp.Column):
                if not col_node.table:
                    col_node.set("table", exp.to_identifier(dataset.table))
        select_exprs.append(metric_ast.as_(metric.name))

    query = exp.select(*select_exprs).from_(exp.to_table(dataset.table))
    rel_map = {r.target: r for r in dataset.relations}
    ds_map = domain.dataset_map()
    for rel_target in needed_targets:
        rel = rel_map[rel_target]
        target_ds = ds_map[rel_target]
        on_expr = _parse_join_on(rel.on, dialect)
        query = query.join(exp.to_table(target_ds.table), on=on_expr, join_type=rel.join_type.lower())

    if contract.time_range is not None:
        time_field = contract.time_range.field or dataset.default_time_field
        if not time_field or time_field not in dims:
            raise ContractValidationError("Valid time field is required when time_range is provided.")
        time_col = _col_ref(dims[time_field], dataset.table if qualify else None)
        query = query.where(time_col >= exp.Literal.string(contract.time_range.start.isoformat()))
        query = query.where(time_col <= exp.Literal.string(contract.time_range.end.isoformat()))

    for clause, _, dim, target_ds in resolved_filters:
        query = query.where(_filter_expr(clause, dim, target_ds.table if qualify else None))
    if group_exprs:
        query = query.group_by(*group_exprs)

    valid_sort_fields = set(alias_map) | set(contract.metrics)
    for order in contract.order_by:
        if order.field not in valid_sort_fields:
            raise ContractValidationError(f"Order field {order.field!r} must be in selected fields.")
        col_ref = exp.column(alias_map.get(order.field, order.field))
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
