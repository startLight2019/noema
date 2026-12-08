"""Pure builder helpers constructing TurnResult and AG-UI event sequences."""

from __future__ import annotations

from typing import Literal

from noema.agent.diagnostics import classify_error, new_trace_id
from noema.agent.schemas import AgUiEvent, TurnResult
from noema.core.executor import QueryExecutionResult
from noema.core.insights import build_insight_narrative, suggest_followups
from noema.core.models import QueryContract, SemanticDomain
from noema.core.state import ClarificationRequest, SessionQueryState


def build_error_turn(
    *,
    session_id: str,
    state: SessionQueryState,
    events: list[AgUiEvent],
    exc: Exception,
    stage: str,
    model: str,
    dialect: str,
    attempts: int,
    attempt_errors: list[str] | None = None,
) -> TurnResult:
    """Build a failed or denied TurnResult carrying structured ErrorDetail."""
    trace_id = new_trace_id()
    detail = classify_error(
        exc,
        trace_id=trace_id,
        stage=stage,
        model=model,
        dialect=dialect,
        attempts=attempts,
        attempt_errors=tuple(attempt_errors or ()),
    )
    events.append(
        AgUiEvent(
            type="RUN_ERROR",
            payload={"error": detail.summary, "error_detail": detail.model_dump(mode="json")},
        )
    )
    status_val: Literal["denied", "failed"] = (
        "denied" if detail.category == "permission_denied" else "failed"
    )
    return TurnResult(
        session_id=session_id,
        status=status_val,
        source="error",
        state=state,
        events=tuple(events),
        summary=detail.summary,
        attempts=attempts,
        error_detail=detail,
    )


def build_clarify_turn(
    *,
    session_id: str,
    prev: SessionQueryState,
    question: str,
    clarification: ClarificationRequest,
    events: list[AgUiEvent],
    attempts: int,
) -> tuple[SessionQueryState, TurnResult]:
    """Build a clarification TurnResult and next session state."""
    next_state = prev.model_copy(
        update={"last_question": question, "pending_clarification": clarification}
    )
    events.extend([
        AgUiEvent(type="STEP_FINISHED", payload={"step": "clarify"}),
        AgUiEvent(
            type="CUSTOM",
            payload={"name": "clarification", **clarification.model_dump(mode="json")},
        ),
        AgUiEvent(type="RUN_FINISHED", payload={"session_id": session_id}),
    ])
    result = TurnResult(
        session_id=session_id,
        status="clarify",
        source="clarify",
        clarification=clarification,
        state=next_state,
        events=tuple(events),
        summary=clarification.question,
        attempts=attempts,
    )
    return next_state, result


def build_execution_turn(
    *,
    session_id: str,
    prev: SessionQueryState,
    question: str,
    execution: QueryExecutionResult,
    contract: QueryContract | None,
    source: Literal["trusted_asset", "governed", "exploratory"],
    summary: str,
    events: list[AgUiEvent],
    attempts: int,
    domain: SemanticDomain | None = None,
    insight: bool = True,
) -> tuple[SessionQueryState, TurnResult]:
    """Build a completed TurnResult and updated session state."""
    suggestions = suggest_followups(execution, contract, domain) if insight else ()
    if insight:
        summary = f"{summary}\n\n💡 {build_insight_narrative(execution, contract, domain)}"
    next_state = SessionQueryState(
        session_id=session_id,
        turn_count=prev.turn_count + 1,
        last_question=question,
        last_track=execution.compiled.track,
        last_contract=contract if contract is not None else prev.last_contract,
        last_snapshot_hash=execution.snapshot_hash,
        pending_clarification=None,
    )
    events.extend([
        AgUiEvent(type="STEP_FINISHED", payload={"step": source}),
        AgUiEvent(type="STATE_SNAPSHOT", payload=next_state.model_dump(mode="json")),
        AgUiEvent(
            type="CUSTOM",
            payload={
                "name": "evidence",
                "source": source,
                "sql": execution.compiled.sql,
                "snapshot_hash": execution.snapshot_hash,
            },
        ),
        AgUiEvent(type="TEXT_MESSAGE_CONTENT", payload={"delta": summary}),
        AgUiEvent(type="CUSTOM", payload={"name": "suggestions", "questions": list(suggestions)}),
        AgUiEvent(type="RUN_FINISHED", payload={"session_id": session_id}),
    ])
    result = TurnResult(
        session_id=session_id,
        status="completed",
        source=source,
        execution=execution,
        state=next_state,
        events=tuple(events),
        summary=summary,
        attempts=attempts,
        suggested_questions=suggestions,
    )
    return next_state, result
