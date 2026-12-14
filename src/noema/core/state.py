"""Explicit conversation query state, structured clarification, and follow-up patch merging."""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any, Literal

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


class BoundedSessionCache(OrderedDict[str, SessionQueryState]):
    """Thread-safe bounded LRU cache preventing unbounded in-memory session growth."""

    def __init__(self, max_size: int = 500) -> None:
        super().__init__()
        self.max_size = max(1, int(max_size))
        self._lock = threading.RLock()

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            if key in self:
                self.move_to_end(key)
                return super().__getitem__(key)
            return default

    def __getitem__(self, key: str) -> SessionQueryState:
        with self._lock:
            self.move_to_end(key)
            return super().__getitem__(key)

    def __setitem__(self, key: str, value: SessionQueryState) -> None:
        with self._lock:
            if key in self:
                self.move_to_end(key)
            super().__setitem__(key, value)
            while len(self) > self.max_size:
                self.popitem(last=False)

    def pop(self, key: str, *args: Any) -> Any:
        with self._lock:
            return super().pop(key, *args)

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return super().__contains__(key)

    def clear(self) -> None:
        with self._lock:
            super().clear()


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
