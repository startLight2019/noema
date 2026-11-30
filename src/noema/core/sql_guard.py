"""AST read-only gate, table whitelist validation, and RLS subquery wrapping via sqlglot."""

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from noema.core.errors import ContractValidationError, PermissionDeniedError, UnsafeSqlError
from noema.core.models import ColumnMask, Dialect, SemanticDomain, UserContext

FORBIDDEN_FUNCTIONS: frozenset[str] = frozenset({
    "sleep",
    "benchmark",
    "load_file",
    "pg_sleep",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "dblink",
    "dblink_exec",
    "lo_import",
    "lo_export",
    "query_to_xml",
})

FORBIDDEN_EXPRESSIONS: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Into,
    exp.Set,
    exp.Merge,
    exp.TruncateTable,
    exp.Grant,
    exp.Revoke,
)


def assert_safe_functions(tree: exp.Expression) -> None:
    """Reject dangerous side-effect or file-access SQL functions anywhere in the AST."""
    for func in tree.find_all(exp.Func):
        name = (func.name if isinstance(func, exp.Anonymous) else func.sql_name()).lower()
        if name in FORBIDDEN_FUNCTIONS:
            raise UnsafeSqlError(f"Forbidden SQL function detected: {name}")


def assert_read_only_select(sql: str, dialect: Dialect) -> exp.Expression:
    """Verify that raw SQL is a single read-only SELECT/UNION query without dangerous constructs."""
    if not sql or not sql.strip():
        raise UnsafeSqlError("SQL must not be empty.")
    try:
        statements = [stmt for stmt in sqlglot.parse(sql, read=dialect) if stmt is not None]
    except ParseError as exc:
        raise UnsafeSqlError(f"Invalid {dialect} SQL syntax: {exc}") from exc
    if len(statements) != 1:
        raise UnsafeSqlError("Exactly one SQL statement is allowed; multi-statement SQL is blocked.")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union)):
        raise UnsafeSqlError(f"Only SELECT queries are allowed, got {type(tree).__name__}.")
    for forbidden_type in FORBIDDEN_EXPRESSIONS:
        if tree.find(forbidden_type) is not None:
            raise UnsafeSqlError(f"Forbidden write/DDL operation: {forbidden_type.__name__}")
    assert_safe_functions(tree)
    return tree


def _parse_row_policy(expression: str, dialect: Dialect) -> exp.Expression:
    try:
        cond = sqlglot.parse_one(f"SELECT 1 WHERE {expression}", read=dialect)
    except ParseError as exc:
        raise ContractValidationError(f"Invalid row policy expression {expression!r}: {exc}") from exc
    where = cond.args.get("where")
    if where is None or where.this is None:
        raise ContractValidationError(f"Empty row policy expression: {expression!r}")
    assert_safe_functions(where.this)
    if where.this.find(exp.Select) is not None:
        raise ContractValidationError("Row policy expression must not contain subqueries.")
    return where.this


def _wrap_table_with_policies(
    table_node: exp.Table,
    policies: list[str],
    dialect: Dialect,
) -> None:
    alias = table_node.alias or table_node.name
    base_table = exp.Table(
        this=table_node.args.get("this"),
        db=table_node.args.get("db"),
        catalog=table_node.args.get("catalog"),
    )
    inner = exp.select("*").from_(base_table)
    for policy_sql in policies:
        inner = inner.where(_parse_row_policy(policy_sql, dialect))
    wrapped = exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier(alias)))
    table_node.replace(wrapped)


def enforce_limit(tree: exp.Expression, max_limit: int) -> None:
    """Ensure the outer query has a LIMIT no greater than max_limit."""
    existing = tree.args.get("limit")
    if existing is None:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(max_limit)))
        return
    expr = existing.expression
    if isinstance(expr, exp.Literal) and expr.is_int:
        if int(expr.this) > max_limit:
            existing.set("expression", exp.Literal.number(max_limit))
    else:
        existing.set("expression", exp.Literal.number(max_limit))


def apply_security_and_limit(
    tree: exp.Expression,
    domain: SemanticDomain,
    user_context: UserContext,
    dialect: Dialect,
    max_limit: int,
) -> tuple[exp.Expression, tuple[str, ...], tuple[str, ...], tuple[ColumnMask, ...]]:
    """Enforce table whitelist, dataset RBAC, AST row-policy wrapping, and row limit."""
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE) if cte.alias_or_name}
    table_map = domain.table_to_dataset()
    # Snapshot Table nodes before AST replacement so newly wrapped inner tables are not revisited.
    table_nodes = [t for t in tree.find_all(exp.Table) if t.name.lower() not in cte_names]
    if not table_nodes:
        raise PermissionDeniedError("Query must reference at least one governed physical table.")

    referenced_tables: list[str] = []
    applied_policies: list[str] = []
    relevant_masks: list[ColumnMask] = []
    seen_datasets: set[str] = set()

    for table_node in table_nodes:
        dataset = table_map.get(table_node.name.lower())
        if dataset is None:
            raise PermissionDeniedError(f"Unknown or unmodeled table blocked: {table_node.name}")
        if (
            user_context.allowed_datasets is not None
            and dataset.name not in user_context.allowed_datasets
        ):
            raise PermissionDeniedError(f"Access denied to dataset: {dataset.name}")

        referenced_tables.append(dataset.table)
        ds_policies = [p.expression for p in user_context.row_policies if p.dataset == dataset.name]
        if ds_policies:
            _wrap_table_with_policies(table_node, ds_policies, dialect)
            applied_policies.extend(ds_policies)

        if dataset.name not in seen_datasets:
            seen_datasets.add(dataset.name)
            relevant_masks.extend(m for m in user_context.column_masks if m.dataset == dataset.name)

    enforce_limit(tree, max_limit)
    return (
        tree,
        tuple(dict.fromkeys(referenced_tables)),
        tuple(dict.fromkeys(applied_policies)),
        tuple(relevant_masks),
    )
