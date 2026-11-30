"""Pure deterministic schema profiler converting inspected tables into SemanticDomain drafts."""

from __future__ import annotations

from noema.core.models import (
    DimensionDef,
    FrozenModel,
    MetricDef,
    RelationDef,
    SemanticDataset,
    SemanticDomain,
)

_TIME_TYPES = ("date", "datetime", "timestamp")
_NUMERIC_TYPES = ("int", "bigint", "smallint", "decimal", "numeric", "float", "double", "real")


class ColumnSchema(FrozenModel):
    """Physical column metadata extracted from an information schema."""

    name: str
    data_type: str
    nullable: bool = True
    primary_key: bool = False
    comment: str = ""


class ForeignKeySchema(FrozenModel):
    """Physical foreign key constraint metadata."""

    column: str
    referred_table: str
    referred_column: str


class TableSchema(FrozenModel):
    """Physical table metadata extracted by a datasource adapter."""

    name: str
    comment: str = ""
    columns: tuple[ColumnSchema, ...] = ()
    foreign_keys: tuple[ForeignKeySchema, ...] = ()


def _normalize_dim_type(data_type: str) -> str:
    lower = data_type.lower()
    if "datetime" in lower or "timestamp" in lower:
        return "datetime"
    if "date" in lower:
        return "date"
    if "bool" in lower:
        return "boolean"
    if any(tok in lower for tok in _NUMERIC_TYPES):
        return "number"
    return "string"


def _is_numeric_type(data_type: str) -> bool:
    lower = data_type.lower()
    return any(tok in lower for tok in _NUMERIC_TYPES)


def _is_id_column(col: ColumnSchema, fk_cols: set[str]) -> bool:
    lower = col.name.lower()
    return col.primary_key or lower in fk_cols or lower == "id" or lower.endswith("_id")


def profile_to_semantic_domain(
    domain_name: str,
    datasource_name: str,
    tables: list[TableSchema] | tuple[TableSchema, ...],
    samples_by_table: dict[str, dict[str, list[str]]] | None = None,
) -> SemanticDomain:
    """Convert inspected physical table schemas and sample values into a SemanticDomain draft."""
    samples_by_table = samples_by_table or {}
    table_to_ds = {t.name.lower(): t.name for t in tables}
    datasets: list[SemanticDataset] = []

    for table in tables:
        fk_cols = {fk.column.lower() for fk in table.foreign_keys}
        table_samples = samples_by_table.get(table.name, {})
        dimensions: list[DimensionDef] = []
        metrics: list[MetricDef] = []
        default_time_field: str | None = None

        for col in table.columns:
            dim_type = _normalize_dim_type(col.data_type)
            is_time = dim_type in ("date", "datetime") or any(
                t in col.data_type.lower() for t in _TIME_TYPES
            )
            if is_time and default_time_field is None:
                default_time_field = col.name

            if _is_numeric_type(col.data_type) and not _is_id_column(col, fk_cols):
                label = col.comment.strip() or col.name
                metrics.append(
                    MetricDef(
                        name=col.name,
                        label=label,
                        expression=f"SUM({col.name})",
                        additive=True,
                    )
                )
            elif not col.primary_key:
                raw_vals = table_samples.get(col.name, [])
                dimensions.append(
                    DimensionDef(
                        name=col.name,
                        column=col.name,
                        type=dim_type,  # type: ignore[arg-type]
                        aliases=(col.comment.strip(),) if col.comment.strip() else (),
                        sample_values=tuple(str(v) for v in raw_vals if v is not None),
                    )
                )

        metrics.append(
            MetricDef(
                name="row_count",
                label="记录数",
                expression="COUNT(*)",
                additive=True,
            )
        )

        relations = [
            RelationDef(
                target=table_to_ds.get(fk.referred_table.lower(), fk.referred_table),
                join_type="LEFT",
                on=f"{table.name}.{fk.column} = {fk.referred_table}.{fk.referred_column}",
            )
            for fk in table.foreign_keys
        ]

        datasets.append(
            SemanticDataset(
                name=table.name,
                datasource=datasource_name,
                table=table.name,
                description=table.comment,
                default_time_field=default_time_field,
                dimensions=tuple(dimensions),
                metrics=tuple(metrics),
                relations=tuple(relations),
            )
        )

    return SemanticDomain(
        version=1,
        domain=domain_name,
        description=f"Auto-profiled semantic draft for {datasource_name}",
        datasets=tuple(datasets),
    )
