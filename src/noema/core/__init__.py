"""Deterministic kernel for Noema: semantic models, contracts, compiler, and masking."""

from noema.core.compiler import assert_read_only_select, compile_exploratory, compile_governed
from noema.core.errors import (
    ContractValidationError,
    NoemaError,
    PermissionDeniedError,
    UnsafeSqlError,
)
from noema.core.masking import apply_column_masks, compute_snapshot_hash
from noema.core.models import (
    ColumnMask,
    CompiledQuery,
    Dialect,
    DimensionDef,
    FilterClause,
    MetricDef,
    OrderClause,
    QueryContract,
    RelationDef,
    RowPolicy,
    SemanticDataset,
    SemanticDomain,
    TimeRange,
    UserContext,
)
from noema.core.semantic import dump_semantic_domain, load_semantic_domain

__all__ = [
    "ColumnMask",
    "CompiledQuery",
    "ContractValidationError",
    "Dialect",
    "DimensionDef",
    "FilterClause",
    "MetricDef",
    "NoemaError",
    "OrderClause",
    "PermissionDeniedError",
    "QueryContract",
    "RelationDef",
    "RowPolicy",
    "SemanticDataset",
    "SemanticDomain",
    "TimeRange",
    "UnsafeSqlError",
    "UserContext",
    "apply_column_masks",
    "assert_read_only_select",
    "compile_exploratory",
    "compile_governed",
    "compute_snapshot_hash",
    "dump_semantic_domain",
    "load_semantic_domain",
]
