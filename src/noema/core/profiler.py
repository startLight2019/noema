"""Pure deterministic schema profiler converting inspected tables into SemanticDomain drafts."""

from __future__ import annotations

import re
from collections import Counter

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
_TBL_PREFIXES = ("ads_", "dws_", "dwd_", "ods_", "dim_", "fact_", "t_", "tb_", "biz_", "sys_")
_DOMAIN_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


def normalize_domain_slug(raw: str) -> str:
    """Normalize arbitrary text into a valid snake_case SemanticDomain identifier."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
    if cleaned and cleaned[0].isdigit():
        cleaned = f"d_{cleaned}"
    cleaned = cleaned[:40].strip("_")
    return cleaned if _DOMAIN_SLUG_RE.match(cleaned) else ""


def _strip_table_prefix(table_name: str) -> str:
    low = table_name.strip().lower()
    for pfx in _TBL_PREFIXES:
        if low.startswith(pfx) and len(low) > len(pfx):
            return low[len(pfx) :]
    return low


def infer_domain_name(
    tables: list[TableSchema] | tuple[TableSchema, ...],
    datasource_name: str = "",
) -> str:
    """Derive a meaningful SemanticDomain identifier from table stems or datasource label."""
    stems = [_strip_table_prefix(t.name) for t in tables if t.name.strip()]
    if len(stems) == 1:
        single = normalize_domain_slug(stems[0])
        if single:
            return single
    elif len(stems) > 1:
        head_counts = Counter(
            tok for stem in stems if (tok := stem.split("_", 1)[0]) and len(tok) >= 2
        )
        if head_counts:
            top_tok, count = head_counts.most_common(1)[0]
            if count >= 2:
                multi = normalize_domain_slug(f"{top_tok}_domain")
                if multi:
                    return multi
    ds_slug = normalize_domain_slug(datasource_name)
    if ds_slug and ds_slug not in ("demo_sales_db", "custom_db", "default", "sales", "sales_demo"):
        return ds_slug
    if stems:
        fallback = normalize_domain_slug(f"{stems[0]}_domain")
        if fallback:
            return fallback
    return "custom_domain"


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
