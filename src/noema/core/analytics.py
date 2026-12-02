"""Deterministic built-in analytics operators covering 80% of common BI tasks."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from noema.core.models import FrozenModel


class PeriodComparison(FrozenModel):
    """Deterministic period-over-period comparison result."""

    current: float
    previous: float
    delta: float
    pct_change: float | None
    direction: Literal["increase", "decrease", "flat"]


class RankedShareRow(FrozenModel):
    """Single row in a descending ranking and share breakdown."""

    group: str
    value: float
    rank: int
    share: float
    cumulative_share: float


class AttributionRow(FrozenModel):
    """Additive contribution of one dimension value to overall period delta."""

    group: str
    base: float
    current: float
    delta: float
    share_of_net_delta: float | None
    direction: Literal["increase", "decrease", "flat"]


class AttributionResult(FrozenModel):
    """Complete additive dimension attribution guaranteed to sum to total_delta."""

    total_base: float
    total_current: float
    total_delta: float
    rows: tuple[AttributionRow, ...]


def _direction(delta: float) -> Literal["increase", "decrease", "flat"]:
    if abs(delta) < 1e-12:
        return "flat"
    return "increase" if delta > 0 else "decrease"


def compute_period_comparison(current: float, previous: float) -> PeriodComparison:
    """Compute delta and percentage change between current and previous values."""
    curr_f = float(current)
    prev_f = float(previous)
    delta = curr_f - prev_f
    pct = None if abs(prev_f) < 1e-12 else delta / abs(prev_f)
    return PeriodComparison(
        current=curr_f,
        previous=prev_f,
        delta=delta,
        pct_change=pct,
        direction=_direction(delta),
    )


def compute_shares_and_ranking(
    rows: Sequence[Mapping[str, Any]],
    group_col: str,
    metric_col: str,
    top_n: int = 10,
) -> list[RankedShareRow]:
    """Sort rows descending by metric_col and compute rank, share, and cumulative share."""
    parsed = [
        (str(row.get(group_col, "")), float(row.get(metric_col) or 0.0))
        for row in rows
    ]
    parsed.sort(key=lambda item: item[1], reverse=True)
    total = sum(val for _, val in parsed)
    results: list[RankedShareRow] = []
    cum = 0.0
    for idx, (group, val) in enumerate(parsed[:top_n], start=1):
        share = 0.0 if abs(total) < 1e-12 else val / total
        cum += share
        results.append(
            RankedShareRow(
                group=group,
                value=val,
                rank=idx,
                share=share,
                cumulative_share=cum,
            )
        )
    return results


def compute_additive_attribution(
    rows: Sequence[Mapping[str, Any]],
    group_col: str,
    base_col: str,
    current_col: str,
) -> AttributionResult:
    """Decompose net delta across dimension groups with exact additive reconciliation."""
    entries: list[tuple[str, float, float, float]] = []
    total_base = 0.0
    total_current = 0.0
    for row in rows:
        base_v = float(row.get(base_col) or 0.0)
        curr_v = float(row.get(current_col) or 0.0)
        delta_v = curr_v - base_v
        total_base += base_v
        total_current += curr_v
        entries.append((str(row.get(group_col, "")), base_v, curr_v, delta_v))

    total_delta = total_current - total_base
    entries.sort(key=lambda item: abs(item[3]), reverse=True)

    attr_rows = tuple(
        AttributionRow(
            group=group,
            base=base_v,
            current=curr_v,
            delta=delta_v,
            share_of_net_delta=None if abs(total_delta) < 1e-12 else delta_v / total_delta,
            direction=_direction(delta_v),
        )
        for group, base_v, curr_v, delta_v in entries
    )
    return AttributionResult(
        total_base=total_base,
        total_current=total_current,
        total_delta=total_delta,
        rows=attr_rows,
    )


def build_xlsx_workbook_bytes(
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
    title: str = "Noema Report",
    metadata: Mapping[str, str] | None = None,
) -> bytes:
    """Serialize tabular rows and optional governance metadata into an XLSX byte buffer."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = title[:31] or "Report"
    ws.append(list(columns))
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append([row.get(col) for col in columns])
    ws.freeze_panes = "A2"

    for idx, col_name in enumerate(columns, start=1):
        max_len = max(
            [len(str(col_name)), *(len(str(row.get(col_name, ""))) for row in rows)],
            default=10,
        )
        ws.column_dimensions[get_column_letter(idx)].width = min(max(max_len + 4, 12), 48)

    if metadata:
        meta_ws = wb.create_sheet("口径与审计说明")
        meta_ws.append(["审计项", "内容"])
        for cell in meta_ws[1]:
            cell.font = Font(bold=True)
        for key, value in metadata.items():
            meta_ws.append([key, value])
        meta_ws.column_dimensions["A"].width = 22
        meta_ws.column_dimensions["B"].width = 84

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_rows_to_xlsx(
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
    output_path: Path,
    title: str = "Noema Report",
    metadata: Mapping[str, str] | None = None,
) -> Path:
    """Export tabular rows to a clean, styled XLSX workbook."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(build_xlsx_workbook_bytes(columns, rows, title=title, metadata=metadata))
    return dest
