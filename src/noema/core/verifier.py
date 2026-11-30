"""Deterministic claim verifier recomputing sums, shares, and delta identities."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import Field

from noema.core.models import FrozenModel


class AnalysisClaim(FrozenModel):
    """Mathematical assertion declared by an analysis output to be independently verified."""

    kind: Literal["sum_equals", "share_sum", "delta_consistent"]
    row_field: str = Field(min_length=1)
    total_key: str = ""
    base_field: str = "base"
    current_field: str = "current"
    expected_share_sum: float = 1.0


class ClaimViolation(FrozenModel):
    """Details of a single failed mathematical verification."""

    kind: str
    message: str


class VerificationReport(FrozenModel):
    """Summary of deterministic verification across all declared claims."""

    passed: bool
    checked_count: int
    violations: tuple[ClaimViolation, ...] = ()


def verify_analysis_claims(
    rows: Sequence[Mapping[str, Any]],
    totals: Mapping[str, Any],
    claims: Sequence[AnalysisClaim],
    *,
    tolerance: float = 1e-4,
) -> VerificationReport:
    """Recompute every declared mathematical claim against raw rows and totals."""
    violations: list[ClaimViolation] = []

    for claim in claims:
        if claim.kind == "sum_equals":
            if claim.total_key not in totals:
                violations.append(
                    ClaimViolation(
                        kind=claim.kind,
                        message=f"Missing total_key {claim.total_key!r} for sum_equals check.",
                    )
                )
                continue
            row_sum = sum(float(r.get(claim.row_field) or 0.0) for r in rows)
            declared_total = float(totals[claim.total_key])
            if abs(row_sum - declared_total) > tolerance:
                violations.append(
                    ClaimViolation(
                        kind=claim.kind,
                        message=(
                            f"Sum of {claim.row_field!r} ({row_sum:.6f}) != "
                            f"totals[{claim.total_key!r}] ({declared_total:.6f})"
                        ),
                    )
                )

        elif claim.kind == "share_sum":
            share_sum = sum(float(r.get(claim.row_field) or 0.0) for r in rows)
            if abs(share_sum - claim.expected_share_sum) > tolerance:
                violations.append(
                    ClaimViolation(
                        kind=claim.kind,
                        message=(
                            f"Sum of shares {claim.row_field!r} ({share_sum:.6f}) != "
                            f"{claim.expected_share_sum:.6f}"
                        ),
                    )
                )

        elif claim.kind == "delta_consistent":
            for idx, row in enumerate(rows):
                base_val = float(row.get(claim.base_field) or 0.0)
                curr_val = float(row.get(claim.current_field) or 0.0)
                delta_val = float(row.get(claim.row_field) or 0.0)
                expected = curr_val - base_val
                if abs(expected - delta_val) > tolerance:
                    violations.append(
                        ClaimViolation(
                            kind=claim.kind,
                            message=(
                                f"Row {idx} delta mismatch: {curr_val} - {base_val} = "
                                f"{expected:.6f} != {delta_val:.6f}"
                            ),
                        )
                    )

    return VerificationReport(
        passed=len(violations) == 0,
        checked_count=len(claims),
        violations=tuple(violations),
    )
