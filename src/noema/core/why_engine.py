"""Deterministic multi-step Why root-cause investigation engine with claim verification."""

from __future__ import annotations

from pydantic import Field

from noema.core.analytics import (
    AttributionResult,
    PeriodComparison,
    compute_additive_attribution,
    compute_period_comparison,
)
from noema.core.errors import ContractValidationError
from noema.core.executor import ReadOnlyExecutor, execute_governed_query
from noema.core.models import (
    FilterClause,
    FrozenModel,
    QueryContract,
    SemanticDataset,
    SemanticDomain,
    TimeRange,
    UserContext,
)
from noema.core.verifier import AnalysisClaim, VerificationReport, verify_analysis_claims


class WhyInvestigationRequest(FrozenModel):
    """Input specification for an auditable multi-dimension root-cause investigation."""

    dataset: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    base_period: TimeRange
    current_period: TimeRange
    candidate_dimensions: tuple[str, ...] = ()
    filters: tuple[FilterClause, ...] = ()


class DimensionBreakdown(FrozenModel):
    """Verified additive attribution along a single candidate dimension."""

    dimension: str
    attribution: AttributionResult
    verification: VerificationReport
    top_driver: str | None = None
    top_drag: str | None = None
    compiled_sqls: tuple[str, str]
    snapshot_hashes: tuple[str, str]


class WhyInvestigationReport(FrozenModel):
    """Complete multi-step Why investigation report with verified mathematical claims."""

    dataset: str
    metric: str
    overall: PeriodComparison
    breakdowns: tuple[DimensionBreakdown, ...]
    primary_driver_dimension: str | None = None
    all_claims_verified: bool
    narrative_summary: str


def _resolve_dimensions(
    dataset: SemanticDataset,
    requested: tuple[str, ...],
) -> tuple[str, ...]:
    dims = dataset.dimension_map()
    if requested:
        for name in requested:
            if name not in dims:
                raise ContractValidationError(f"Unknown candidate dimension: {name}")
            if dims[name].type in ("date", "datetime"):
                raise ContractValidationError(f"Dimension {name!r} is temporal; pick category dims.")
        return requested
    return tuple(d.name for d in dataset.dimensions if d.type not in ("date", "datetime"))


def _single_scalar_value(
    dataset: str,
    metric: str,
    period: TimeRange,
    filters: tuple[FilterClause, ...],
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
) -> float:
    contract = QueryContract(
        dataset=dataset,
        metrics=(metric,),
        dimensions=(),
        time_range=period,
        filters=filters,
        limit=1,
    )
    res = execute_governed_query(contract, domain, user_context, adapter)
    if not res.rows:
        return 0.0
    return float(res.rows[0].get(metric) or 0.0)


def _investigate_dimension(
    request: WhyInvestigationRequest,
    dim_name: str,
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
) -> DimensionBreakdown:
    base_contract = QueryContract(
        dataset=request.dataset,
        metrics=(request.metric,),
        dimensions=(dim_name,),
        time_range=request.base_period,
        filters=request.filters,
        limit=500,
    )
    curr_contract = QueryContract(
        dataset=request.dataset,
        metrics=(request.metric,),
        dimensions=(dim_name,),
        time_range=request.current_period,
        filters=request.filters,
        limit=500,
    )
    base_res = execute_governed_query(base_contract, domain, user_context, adapter)
    curr_res = execute_governed_query(curr_contract, domain, user_context, adapter)

    base_map = {str(r[dim_name]): float(r.get(request.metric) or 0.0) for r in base_res.rows}
    curr_map = {str(r[dim_name]): float(r.get(request.metric) or 0.0) for r in curr_res.rows}
    all_groups = sorted(set(base_map) | set(curr_map))
    merged_rows = [
        {"group": g, "base": base_map.get(g, 0.0), "current": curr_map.get(g, 0.0)}
        for g in all_groups
    ]

    attribution = compute_additive_attribution(merged_rows, "group", "base", "current")
    claim_rows = [
        {"base": r.base, "current": r.current, "delta": r.delta} for r in attribution.rows
    ]
    verification = verify_analysis_claims(
        claim_rows,
        {"total_delta": attribution.total_delta},
        [
            AnalysisClaim(kind="sum_equals", row_field="delta", total_key="total_delta"),
            AnalysisClaim(kind="delta_consistent", row_field="delta"),
        ],
    )

    positives = [r for r in attribution.rows if r.delta > 0]
    negatives = [r for r in attribution.rows if r.delta < 0]
    top_driver = max(positives, key=lambda r: r.delta).group if positives else None
    top_drag = min(negatives, key=lambda r: r.delta).group if negatives else None

    return DimensionBreakdown(
        dimension=dim_name,
        attribution=attribution,
        verification=verification,
        top_driver=top_driver,
        top_drag=top_drag,
        compiled_sqls=(base_res.compiled.sql, curr_res.compiled.sql),
        snapshot_hashes=(base_res.snapshot_hash, curr_res.snapshot_hash),
    )


def investigate_why(
    request: WhyInvestigationRequest,
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
) -> WhyInvestigationReport:
    """Run governed multi-dimension attribution across base and current periods."""
    dataset = domain.dataset_map().get(request.dataset)
    if dataset is None:
        raise ContractValidationError(f"Unknown dataset: {request.dataset}")
    metric_def = dataset.metric_map().get(request.metric)
    if metric_def is None:
        raise ContractValidationError(f"Unknown metric: {request.metric}")
    if not metric_def.additive:
        raise ContractValidationError(
            f"Metric {request.metric!r} is non-additive; additive Why decomposition is blocked."
        )

    dimensions = _resolve_dimensions(dataset, request.candidate_dimensions)
    base_val = _single_scalar_value(
        request.dataset, request.metric, request.base_period, request.filters,
        domain, user_context, adapter,
    )
    curr_val = _single_scalar_value(
        request.dataset, request.metric, request.current_period, request.filters,
        domain, user_context, adapter,
    )
    overall = compute_period_comparison(curr_val, base_val)

    breakdowns = [
        _investigate_dimension(request, dim_name, domain, user_context, adapter)
        for dim_name in dimensions
    ]
    breakdowns.sort(
        key=lambda bd: max((abs(r.delta) for r in bd.attribution.rows), default=0.0),
        reverse=True,
    )

    primary_dim = breakdowns[0].dimension if breakdowns else None
    all_verified = all(bd.verification.passed for bd in breakdowns)

    pct_str = f"{overall.pct_change * 100:+.1f}%" if overall.pct_change is not None else "N/A"
    summary_parts = [
        (
            f"指标 {metric_def.label}({request.metric}) 从 {overall.previous:,.2f} "
            f"变化至 {overall.current:,.2f}（净变动 {overall.delta:+,.2f}，{pct_str}）。"
        )
    ]
    if breakdowns:
        top_bd = breakdowns[0]
        if top_bd.top_driver:
            summary_parts.append(f"在主要解释维度 {top_bd.dimension} 中，正向拉动最大为 {top_bd.top_driver}。")
        if top_bd.top_drag:
            summary_parts.append(f"负向拖累最大为 {top_bd.top_drag}。")
    return WhyInvestigationReport(
        dataset=request.dataset,
        metric=request.metric,
        overall=overall,
        breakdowns=tuple(breakdowns),
        primary_driver_dimension=primary_dim,
        all_claims_verified=all_verified,
        narrative_summary="".join(summary_parts),
    )
