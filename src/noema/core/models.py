"""Immutable Pydantic v2 contracts for security context, semantics, and compiled queries."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Dialect = Literal["mysql", "postgres"]
TimeGrain = Literal["day", "week", "month", "quarter", "year"]
FilterOperator = Literal["eq", "neq", "gt", "gte", "lt", "lte", "in", "like"]
MaskAction = Literal["hide", "mask_phone", "mask_id", "hash"]


class FrozenModel(BaseModel):
    """Base model enforcing immutability across the deterministic kernel."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class RowPolicy(FrozenModel):
    """Server-enforced row-level security predicate bound to a semantic dataset."""

    dataset: str = Field(min_length=1)
    expression: str = Field(min_length=1)


class ColumnMask(FrozenModel):
    """Post-execution column hiding or masking rule bound to a semantic dataset."""

    dataset: str = Field(min_length=1)
    column: str = Field(min_length=1)
    action: MaskAction


class UserContext(FrozenModel):
    """Trusted server-side user identity and data boundary, never authored by LLMs."""

    user_id: str = Field(min_length=1)
    roles: tuple[str, ...] = ()
    allowed_datasets: frozenset[str] | None = None
    allow_exploratory_sql: bool = False
    row_policies: tuple[RowPolicy, ...] = ()
    column_masks: tuple[ColumnMask, ...] = ()


class DimensionDef(FrozenModel):
    """Governed dimension definition mapped to a physical column."""

    name: str = Field(min_length=1)
    column: str = Field(min_length=1)
    type: Literal["string", "number", "date", "datetime", "boolean"] = "string"
    aliases: tuple[str, ...] = ()
    sample_values: tuple[str, ...] = ()


class MetricDef(FrozenModel):
    """Governed metric definition with an aggregate SQL expression."""

    name: str = Field(min_length=1)
    label: str = Field(min_length=1)
    expression: str = Field(min_length=1)
    aliases: tuple[str, ...] = ()
    additive: bool = True
    unit: str = ""


class RelationDef(FrozenModel):
    """Explicitly modeled join relationship between datasets."""

    target: str = Field(min_length=1)
    join_type: Literal["INNER", "LEFT"] = "LEFT"
    on: str = Field(min_length=1)


class SemanticDataset(FrozenModel):
    """Governed dataset backed by a physical table."""

    name: str = Field(min_length=1)
    datasource: str = Field(min_length=1)
    table: str = Field(min_length=1)
    description: str = ""
    default_time_field: str | None = None
    dimensions: tuple[DimensionDef, ...] = ()
    metrics: tuple[MetricDef, ...] = ()
    relations: tuple[RelationDef, ...] = ()

    def dimension_map(self) -> dict[str, DimensionDef]:
        return {dim.name: dim for dim in self.dimensions}

    def metric_map(self) -> dict[str, MetricDef]:
        return {metric.name: metric for metric in self.metrics}


class SemanticDomain(FrozenModel):
    """Scoped semantic domain bounding tables and metrics for an agent."""

    version: int = 1
    domain: str = Field(min_length=1)
    description: str = ""
    datasets: tuple[SemanticDataset, ...] = ()

    def dataset_map(self) -> dict[str, SemanticDataset]:
        return {ds.name: ds for ds in self.datasets}

    def table_to_dataset(self) -> dict[str, SemanticDataset]:
        return {ds.table.lower(): ds for ds in self.datasets}


class TimeRange(FrozenModel):
    """Inclusive date range filter."""

    start: date
    end: date
    field: str | None = None


class FilterClause(FrozenModel):
    """Structured dimension predicate in a governed query contract."""

    field: str = Field(min_length=1)
    op: FilterOperator = "eq"
    value: Any


class OrderClause(FrozenModel):
    """Sort specification referencing a dimension or metric name."""

    field: str = Field(min_length=1)
    direction: Literal["asc", "desc"] = "desc"


class QueryContract(FrozenModel):
    """Track A structured query proposal emitted by the agent and compiled deterministically."""

    track: Literal["governed"] = "governed"
    dataset: str = Field(min_length=1)
    metrics: tuple[str, ...] = Field(min_length=1)
    dimensions: tuple[str, ...] = ()
    time_range: TimeRange | None = None
    time_grain: TimeGrain | None = None
    filters: tuple[FilterClause, ...] = ()
    order_by: tuple[OrderClause, ...] = ()
    limit: int = Field(default=500, ge=1, le=5000)


class CompiledQuery(FrozenModel):
    """Auditable output produced by the deterministic compiler."""

    track: Literal["governed", "exploratory"]
    dialect: Dialect
    sql: str
    tables: tuple[str, ...]
    applied_row_policies: tuple[str, ...] = ()
    column_masks: tuple[ColumnMask, ...] = ()
