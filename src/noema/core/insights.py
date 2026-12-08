"""Deterministic result insights and follow-up suggestions, zero LLM involved."""

from __future__ import annotations

from typing import Any

from noema.core.executor import QueryExecutionResult
from noema.core.models import QueryContract, SemanticDomain

_TIME_HINTS = ("date", "month", "week", "quarter", "year", "日期", "月份", "周", "季度", "年")


def _fmt_number(val: Any) -> str:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return f"{val:,.0f}" if abs(float(val)) >= 1000 else f"{val:g}"
    return str(val)


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _numeric_metrics(execution: QueryExecutionResult, contract: QueryContract | None) -> list[str]:
    metric_names = set(contract.metrics) if contract else set()
    first_row = execution.rows[0] if execution.rows else {}
    return [
        col
        for col in execution.columns
        if col in metric_names or _is_number(first_row.get(col))
    ]


def _dataset_for_contract(
    contract: QueryContract | None, domain: SemanticDomain | None
) -> Any:
    if contract is None or domain is None:
        return None
    return next((d for d in domain.datasets if d.name == contract.dataset), None)


def _metric_label(col: str, dataset: Any) -> str:
    if dataset is not None:
        for m in dataset.metrics:
            if m.name == col:
                return str(m.label or col)
    return col


def _dim_label(col: str, dataset: Any) -> str:
    if dataset is not None:
        for d in dataset.dimensions:
            if d.name == col:
                return str(d.aliases[0] if d.aliases else col)
    return col


def _trend_sentence(rows: tuple[dict[str, Any], ...], metric: str, time_label: str) -> str | None:
    if len(rows) < 2:
        return None
    values = [r.get(metric) for r in rows]
    if not all(_is_number(v) for v in values):
        return None
    nums = [float(v) for v in values]  # type: ignore[arg-type]
    first_val, last_val = nums[0], nums[-1]
    if first_val == 0:
        return None
    change = (last_val - first_val) / abs(first_val) * 100
    direction = "上升" if change > 2 else ("下降" if change < -2 else "保持平稳")
    return f"按「{time_label}」排列整体呈{direction}趋势（首期 {_fmt_number(first_val)} → 末期 {_fmt_number(last_val)}，约 {change:+.1f}%）。"


def build_insight_narrative(
    execution: QueryExecutionResult,
    contract: QueryContract | None,
    domain: SemanticDomain | None = None,
) -> str:
    """Deterministic Chinese narrative over the executed (post-masking) rows."""
    if not execution.rows:
        return "本次查询未返回数据，请检查时间范围或筛选条件后重试。"
    dataset = _dataset_for_contract(contract, domain)
    metrics = _numeric_metrics(execution, contract)
    dim_cols = [c for c in execution.columns if c not in metrics]
    parts: list[str] = [f"共 {execution.row_count} 行结果。"]
    if metrics:
        metric = metrics[0]
        m_label = _metric_label(metric, dataset)
        total = sum(float(r[metric]) for r in execution.rows if _is_number(r.get(metric)))
        parts = [f"共 {execution.row_count} 行结果，{m_label}加总为 {_fmt_number(total)}。"]
    if metrics and dim_cols:
        metric, dim = metrics[0], dim_cols[0]
        d_label = _dim_label(dim, dataset)
        ranked = sorted(
            (r for r in execution.rows if _is_number(r.get(metric))),
            key=lambda r: float(r[metric]),
            reverse=True,
        )
        if ranked:
            top = ranked[0]
            total = sum(float(r[metric]) for r in ranked)
            share = float(top[metric]) / total * 100 if total else 0.0
            lead = (
                f"「{d_label} · {top.get(dim)}」以 {_fmt_number(top[metric])} 领先（占 {share:.0f}%）"
                if len(ranked) > 1
                else f"「{d_label} · {top.get(dim)}」为 {_fmt_number(top[metric])}"
            )
            tail = (
                f"，最低为「{ranked[-1].get(dim)}」（{_fmt_number(ranked[-1][metric])}）"
                if len(ranked) > 2
                else ""
            )
            parts.append(lead + tail + "。")
    time_col = next((c for c in dim_cols if any(h in c.lower() for h in _TIME_HINTS)), None)
    if time_col and metrics:
        trend = _trend_sentence(execution.rows, metrics[0], _dim_label(time_col, dataset))
        if trend:
            parts.append(trend)
    return " ".join(parts)


def suggest_followups(
    execution: QueryExecutionResult,
    contract: QueryContract | None,
    domain: SemanticDomain | None = None,
    max_suggestions: int = 3,
) -> tuple[str, ...]:
    """Deterministic follow-up candidates from the current contract and domain shape."""
    if contract is None:
        return ()
    dataset = _dataset_for_contract(contract, domain)
    metric_label = _metric_label(contract.metrics[0], dataset) if contract.metrics else ""
    candidates: list[str] = []
    if dataset:
        for dim in dataset.dimensions:
            if dim.name not in contract.dimensions and metric_label:
                dim_label = dim.aliases[0] if dim.aliases else dim.name
                candidates.append(f"再按「{dim_label}」拆开看{metric_label}")
        for m in dataset.metrics:
            if m.name not in contract.metrics:
                anchor = next(iter(contract.dimensions), "")
                anchor_label = _dim_label(anchor, dataset) if anchor else ""
                candidates.append(f"看看{f'各{anchor_label}的' if anchor_label else ''}{m.label or m.name}")
    if contract.time_range is not None and metric_label:
        candidates.append(f"把时间切换为上一周期，对比{metric_label}变化")
    if contract.limit is not None and contract.limit < 10:
        candidates.append("把排名扩大到前 10")
    if execution.rows and dataset:
        first_used_dim = next((d for d in dataset.dimensions if d.name in contract.dimensions), None)
        top_value = execution.rows[0].get(first_used_dim.name) if first_used_dim else None
        if top_value is not None and metric_label:
            candidates.append(f"下钻看看「{top_value}」的细分构成")
    return tuple(dict.fromkeys(s for s in candidates if s))[:max_suggestions]
