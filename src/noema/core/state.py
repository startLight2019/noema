"""Explicit conversation query state, structured clarification, and follow-up patch merging."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from noema.core.models import (
    FilterClause,
    FrozenModel,
    OrderClause,
    QueryContract,
    TimeGrain,
    TimeRange,
)


class ClarificationOption(FrozenModel):
    """Single clickable option presented to resolve an ambiguous question."""

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    description: str = ""
    patch: ContractPatch | None = None


class ClarificationRequest(FrozenModel):
    """Structured disambiguation card returned instead of guessing intent."""

    question: str = Field(min_length=1)
    reason: str = ""
    options: tuple[ClarificationOption, ...] = ()


class ContractPatch(FrozenModel):
    """Incremental diff applied deterministically to the previous turn's QueryContract."""

    dimensions: tuple[str, ...] | None = None
    metrics: tuple[str, ...] | None = None
    time_range: TimeRange | None = None
    clear_time_range: bool = False
    time_grain: TimeGrain | None = None
    clear_time_grain: bool = False
    add_filters: tuple[FilterClause, ...] = ()
    remove_filter_fields: tuple[str, ...] = ()
    order_by: tuple[OrderClause, ...] | None = None
    limit: int | None = Field(default=None, ge=1, le=5000)


class SessionQueryState(FrozenModel):
    """Versioned session state enabling deterministic multi-turn follow-ups."""

    session_id: str = Field(min_length=1)
    turn_count: int = 0
    last_question: str = ""
    last_track: Literal["governed", "exploratory"] | None = None
    last_contract: QueryContract | None = None
    last_snapshot_hash: str | None = None
    pending_clarification: ClarificationRequest | None = None


ClarificationOption.model_rebuild()


def apply_contract_patch(previous: QueryContract, patch: ContractPatch) -> QueryContract:
    """Merge a follow-up ContractPatch into an existing QueryContract deterministically."""
    removed = set(patch.remove_filter_fields)
    filter_map: dict[str, FilterClause] = {
        clause.field: clause
        for clause in previous.filters
        if clause.field not in removed
    }
    for clause in patch.add_filters:
        filter_map[clause.field] = clause

    next_time_range = None if patch.clear_time_range else (patch.time_range or previous.time_range)
    next_time_grain = None if patch.clear_time_grain else (patch.time_grain or previous.time_grain)

    return QueryContract(
        dataset=previous.dataset,
        metrics=patch.metrics if patch.metrics is not None else previous.metrics,
        dimensions=patch.dimensions if patch.dimensions is not None else previous.dimensions,
        time_range=next_time_range,
        time_grain=next_time_grain,
        filters=tuple(filter_map.values()),
        order_by=patch.order_by if patch.order_by is not None else previous.order_by,
        limit=patch.limit if patch.limit is not None else previous.limit,
    )
