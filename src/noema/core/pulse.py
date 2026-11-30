"""Proactive metric anomaly detection (Pulse) with automated Why attribution."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from noema.core.analytics import PeriodComparison, compute_period_comparison
from noema.core.errors import ContractValidationError
from noema.core.executor import ReadOnlyExecutor, execute_governed_query
from noema.core.models import (
    FilterClause,
    FrozenModel,
    QueryContract,
    SemanticDomain,
    TimeRange,
    UserContext,
)
from noema.core.why_engine import (
    WhyInvestigationReport,
    WhyInvestigationRequest,
    investigate_why,
)


class PulseRule(FrozenModel):
    """Proactive monitoring rule comparing base and current metric totals."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    dataset: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    base_period: TimeRange
    current_period: TimeRange
    threshold_pct: float = Field(default=0.15, ge=0.0)
    direction: Literal["any", "drop", "spike"] = "any"
    filters: tuple[FilterClause, ...] = ()


class PulseAlert(FrozenModel):
    """Evaluation output of a PulseRule, including automated Why brief when triggered."""

    rule_id: str
    rule_name: str
    triggered: bool
    severity: Literal["info", "warning", "critical"]
    overall: PeriodComparison
    why_report: WhyInvestigationReport | None = None
    markdown_brief: str
    evaluated_at: str


def _scalar_for_period(
    rule: PulseRule,
    period: TimeRange,
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
) -> float:
    contract = QueryContract(
        dataset=rule.dataset,
        metrics=(rule.metric,),
        dimensions=(),
        time_range=period,
        filters=rule.filters,
        limit=1,
    )
    res = execute_governed_query(contract, domain, user_context, adapter)
    if not res.rows:
        return 0.0
    return float(res.rows[0].get(rule.metric) or 0.0)


def _should_trigger(overall: PeriodComparison, rule: PulseRule) -> bool:
    if overall.pct_change is None:
        return abs(overall.delta) > 0 and rule.direction != "drop"
    abs_pct = abs(overall.pct_change)
    if abs_pct < rule.threshold_pct:
        return False
    if rule.direction == "drop":
        return overall.pct_change < 0
    if rule.direction == "spike":
        return overall.pct_change > 0
    return True


def evaluate_pulse_rule(
    rule: PulseRule,
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
) -> PulseAlert:
    """Evaluate a PulseRule and run Why attribution automatically on anomaly."""
    dataset = domain.dataset_map().get(rule.dataset)
    if dataset is None:
        raise ContractValidationError(f"Unknown dataset in PulseRule: {rule.dataset}")
    metric_def = dataset.metric_map().get(rule.metric)
    if metric_def is None:
        raise ContractValidationError(f"Unknown metric in PulseRule: {rule.metric}")

    base_val = _scalar_for_period(rule, rule.base_period, domain, user_context, adapter)
    curr_val = _scalar_for_period(rule, rule.current_period, domain, user_context, adapter)
    overall = compute_period_comparison(curr_val, base_val)
    triggered = _should_trigger(overall, rule)

    severity: Literal["info", "warning", "critical"] = "info"
    if triggered:
        abs_pct = abs(overall.pct_change) if overall.pct_change is not None else 1.0
        severity = "critical" if abs_pct >= rule.threshold_pct * 2 else "warning"

    why_report: WhyInvestigationReport | None = None
    if triggered and metric_def.additive:
        why_req = WhyInvestigationRequest(
            dataset=rule.dataset,
            metric=rule.metric,
            base_period=rule.base_period,
            current_period=rule.current_period,
            filters=rule.filters,
        )
        why_report = investigate_why(why_req, domain, user_context, adapter)

    pct_label = f"{overall.pct_change * 100:+.1f}%" if overall.pct_change is not None else "N/A"
    lines = [
        f"### [{severity.upper()}] {rule.name}",
        (
            f"- 指标 `{metric_def.label}({rule.metric})`：{overall.previous:,.2f} → "
            f"{overall.current:,.2f}（净变动 {overall.delta:+,.2f}，{pct_label}）"
        ),
    ]
    if why_report is not None:
        lines.append(f"- 归因结论：{why_report.narrative_summary}")
        lines.append(
            f"- 数学复算校验：{'通过' if why_report.all_claims_verified else '存在异常'}"
        )
    elif not triggered:
        lines.append(f"- 未超出阈值 ±{rule.threshold_pct * 100:.1f}%，指标平稳。")

    return PulseAlert(
        rule_id=rule.id,
        rule_name=rule.name,
        triggered=triggered,
        severity=severity,
        overall=overall,
        why_report=why_report,
        markdown_brief="\n".join(lines),
        evaluated_at=datetime.now(UTC).isoformat(),
    )
