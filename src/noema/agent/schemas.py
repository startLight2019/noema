"""Pydantic schemas for agent turn proposals, AG-UI events, and turn results."""

from __future__ import annotations

from typing import Any, Literal

from noema.agent.diagnostics import ErrorDetail
from noema.core.executor import QueryExecutionResult
from noema.core.models import FrozenModel, QueryContract
from noema.core.state import ClarificationRequest, ContractPatch, SessionQueryState


class AgUiEvent(FrozenModel):
    """AG-UI compatible streaming event emitted during a query turn."""

    type: str
    payload: dict[str, Any]


class TurnProposal(FrozenModel):
    """Structured turn action proposed by the LLM."""

    action: Literal["query", "patch", "exploratory", "clarify"]
    contract: QueryContract | None = None
    patch: ContractPatch | None = None
    sql: str | None = None
    clarification: ClarificationRequest | None = None
    explanation: str = ""


class TurnResult(FrozenModel):
    """Complete output of a single Noema conversation turn."""

    session_id: str
    status: Literal["completed", "clarify", "denied", "failed"]
    source: Literal["trusted_asset", "governed", "exploratory", "clarify", "error"]
    execution: QueryExecutionResult | None = None
    clarification: ClarificationRequest | None = None
    state: SessionQueryState
    events: tuple[AgUiEvent, ...] = ()
    summary: str = ""
    attempts: int = 0
    suggested_questions: tuple[str, ...] = ()
    error_detail: ErrorDetail | None = None
