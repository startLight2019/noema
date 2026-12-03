"""Deterministic kernel for Noema: semantic models, compiler, state, RAG, and verifier."""

from noema.core.analytics import (
    AttributionResult,
    AttributionRow,
    PeriodComparison,
    RankedShareRow,
    compute_additive_attribution,
    compute_period_comparison,
    compute_shares_and_ranking,
    export_rows_to_xlsx,
)
from noema.core.compiler import assert_read_only_select, compile_exploratory, compile_governed
from noema.core.doc_parser import extract_text_from_document_bytes
from noema.core.doc_sanitizer import (
    DraftAuditIssue,
    DraftAuditReport,
    SanitizedDocResult,
    sanitize_uploaded_markdown,
    validate_semantic_draft,
)
from noema.core.doc_search import DocChunk, DocSearchResult, MarkdownDocIndex
from noema.core.errors import (
    ContractValidationError,
    NoemaError,
    PermissionDeniedError,
    UnsafeSqlError,
)
from noema.core.executor import (
    QueryExecutionResult,
    ReadOnlyExecutor,
    execute_exploratory_query,
    execute_governed_query,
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
from noema.core.profiler import (
    ColumnSchema,
    ForeignKeySchema,
    TableSchema,
    infer_domain_name,
    normalize_domain_slug,
    profile_to_semantic_domain,
)
from noema.core.pulse import PulseAlert, PulseRule, evaluate_pulse_rule
from noema.core.relation_discovery import (
    DiscoveredRelation,
    apply_confirmed_relations,
    discover_candidate_relations,
)
from noema.core.semantic import dump_semantic_domain, load_semantic_domain
from noema.core.state import (
    ClarificationOption,
    ClarificationRequest,
    ContractPatch,
    SessionQueryState,
    apply_contract_patch,
)
from noema.core.trusted_assets import GoldenExample, InMemoryKnowledgeStore, TrustedAsset
from noema.core.verifier import (
    AnalysisClaim,
    ClaimViolation,
    VerificationReport,
    verify_analysis_claims,
)
from noema.core.why_engine import (
    DimensionBreakdown,
    WhyInvestigationReport,
    WhyInvestigationRequest,
    investigate_why,
)

__all__ = [
    "AnalysisClaim",
    "AttributionResult",
    "AttributionRow",
    "ClaimViolation",
    "ClarificationOption",
    "ClarificationRequest",
    "ColumnMask",
    "ColumnSchema",
    "CompiledQuery",
    "ContractPatch",
    "ContractValidationError",
    "Dialect",
    "DimensionBreakdown",
    "DimensionDef",
    "DiscoveredRelation",
    "DocChunk",
    "DocSearchResult",
    "DraftAuditIssue",
    "DraftAuditReport",
    "FilterClause",
    "ForeignKeySchema",
    "GoldenExample",
    "InMemoryKnowledgeStore",
    "MarkdownDocIndex",
    "MetricDef",
    "NoemaError",
    "OrderClause",
    "PeriodComparison",
    "PermissionDeniedError",
    "PulseAlert",
    "PulseRule",
    "QueryContract",
    "QueryExecutionResult",
    "RankedShareRow",
    "ReadOnlyExecutor",
    "RelationDef",
    "RowPolicy",
    "SanitizedDocResult",
    "SemanticDataset",
    "SemanticDomain",
    "SessionQueryState",
    "TableSchema",
    "TimeRange",
    "TrustedAsset",
    "UnsafeSqlError",
    "UserContext",
    "VerificationReport",
    "WhyInvestigationReport",
    "WhyInvestigationRequest",
    "apply_column_masks",
    "apply_confirmed_relations",
    "apply_contract_patch",
    "assert_read_only_select",
    "compile_exploratory",
    "compile_governed",
    "compute_additive_attribution",
    "compute_period_comparison",
    "compute_shares_and_ranking",
    "compute_snapshot_hash",
    "discover_candidate_relations",
    "dump_semantic_domain",
    "evaluate_pulse_rule",
    "execute_exploratory_query",
    "execute_governed_query",
    "export_rows_to_xlsx",
    "extract_text_from_document_bytes",
    "infer_domain_name",
    "investigate_why",
    "load_semantic_domain",
    "normalize_domain_slug",
    "profile_to_semantic_domain",
    "sanitize_uploaded_markdown",
    "validate_semantic_draft",
    "verify_analysis_claims",
]
