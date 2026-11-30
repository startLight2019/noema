"""Explicit state machine orchestrator with AG-UI events and bounded retry."""

from __future__ import annotations

import sqlite3
from typing import Literal

import httpx
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from noema.agent.llm import LlmClient, LlmGatewayError
from noema.agent.prompts import build_planner_prompts
from noema.agent.schemas import AgUiEvent, TurnProposal, TurnResult
from noema.agent.turn_builders import (
    build_clarify_turn,
    build_error_turn,
    build_execution_turn,
)
from noema.core.errors import ContractValidationError, PermissionDeniedError, UnsafeSqlError
from noema.core.executor import (
    QueryExecutionResult,
    ReadOnlyExecutor,
    execute_exploratory_query,
    execute_governed_query,
)
from noema.core.models import QueryContract, SemanticDomain, UserContext
from noema.core.state import (
    ClarificationRequest,
    SessionQueryState,
    apply_contract_patch,
)
from noema.core.trusted_assets import InMemoryKnowledgeStore


class NoemaOrchestrator:
    """Turn-based orchestrator managing state diffs, RAG, retries, and AG-UI events."""

    def __init__(
        self,
        *,
        llm: LlmClient,
        knowledge: InMemoryKnowledgeStore | None = None,
        max_retries: int = 2,
    ) -> None:
        self.llm = llm
        self.knowledge = knowledge or InMemoryKnowledgeStore()
        self.max_retries = max_retries
        self.sessions: dict[str, SessionQueryState] = {}

    def get_state(self, session_id: str) -> SessionQueryState:
        return self.sessions.get(session_id) or SessionQueryState(session_id=session_id)

    def _model_name(self) -> str:
        return str(getattr(self.llm, "model", type(self.llm).__name__))

    def _run_proposal(
        self,
        proposal: TurnProposal,
        state: SessionQueryState,
        domain: SemanticDomain,
        user_context: UserContext,
        adapter: ReadOnlyExecutor,
    ) -> tuple[QueryExecutionResult | None, ClarificationRequest | None, QueryContract | None]:
        if proposal.action == "clarify":
            if proposal.clarification is None:
                raise ContractValidationError("Clarify action requires a clarification payload.")
            return None, proposal.clarification, state.last_contract

        if proposal.action == "patch":
            if state.last_contract is None or proposal.patch is None:
                raise ContractValidationError("Patch requires both previous contract and patch diff.")
            merged = apply_contract_patch(state.last_contract, proposal.patch)
            return execute_governed_query(merged, domain, user_context, adapter), None, merged

        if proposal.action == "query":
            if proposal.contract is None:
                raise ContractValidationError("Query action requires a QueryContract.")
            res = execute_governed_query(proposal.contract, domain, user_context, adapter)
            return res, None, proposal.contract

        if not proposal.sql:
            raise ContractValidationError("Exploratory action requires non-empty sql.")
        res = execute_exploratory_query(proposal.sql, domain, user_context, adapter)
        return res, None, None

    def handle_turn(
        self,
        *,
        session_id: str,
        question: str,
        domain: SemanticDomain,
        user_context: UserContext,
        adapter: ReadOnlyExecutor,
    ) -> TurnResult:
        """Execute one conversation turn with deterministic guards and bounded recovery."""
        prev = self.get_state(session_id)
        model_name = self._model_name()
        events: list[AgUiEvent] = [
            AgUiEvent(type="RUN_STARTED", payload={"session_id": session_id, "question": question})
        ]

        asset = self.knowledge.match_trusted_asset(question)
        if asset is not None:
            events.append(AgUiEvent(type="STEP_STARTED", payload={"step": "trusted_asset"}))
            try:
                execution = execute_governed_query(asset.contract, domain, user_context, adapter)
            except (PermissionDeniedError, SQLAlchemyError, sqlite3.Error, OSError, RuntimeError) as exc:
                return build_error_turn(
                    session_id=session_id,
                    state=prev,
                    events=events,
                    exc=exc,
                    stage="trusted_asset",
                    model=model_name,
                    dialect=adapter.dialect,
                    attempts=0,
                )
            next_state, res = build_execution_turn(
                session_id=session_id,
                prev=prev,
                question=question,
                execution=execution,
                contract=asset.contract,
                source="trusted_asset",
                summary=asset.title,
                events=events,
                attempts=0,
            )
            self.sessions[session_id] = next_state
            return res

        error_feedback: str | None = None
        attempt_errors: list[str] = []
        last_validation_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 2):
            events.append(AgUiEvent(type="STEP_STARTED", payload={"step": "plan", "attempt": attempt}))
            sys_p, usr_p = build_planner_prompts(question, domain, prev, self.knowledge, error_feedback)
            stage = "llm_plan"
            try:
                raw = self.llm.complete_json(sys_p, usr_p)
                stage = "contract_validate"
                proposal = TurnProposal.model_validate(raw)
                stage = "db_execute"
                execution, clarification, new_contract = self._run_proposal(
                    proposal, prev, domain, user_context, adapter
                )
            except (ContractValidationError, UnsafeSqlError, ValidationError, ValueError) as exc:
                error_feedback = str(exc)
                last_validation_exc = exc
                attempt_errors.append(f"第{attempt}次: {exc}")
                events.append(
                    AgUiEvent(type="STEP_FINISHED", payload={"step": "plan", "error": error_feedback})
                )
                continue
            except LlmGatewayError as exc:
                if exc.category == "llm_parse_error":
                    error_feedback = exc.raw_error
                    last_validation_exc = exc
                    attempt_errors.append(f"第{attempt}次: {exc.raw_error}")
                    events.append(
                        AgUiEvent(type="STEP_FINISHED", payload={"step": "plan", "error": error_feedback})
                    )
                    continue
                return build_error_turn(
                    session_id=session_id,
                    state=prev,
                    events=events,
                    exc=exc,
                    stage=stage,
                    model=model_name,
                    dialect=adapter.dialect,
                    attempts=attempt,
                    attempt_errors=attempt_errors,
                )
            except (
                PermissionDeniedError,
                httpx.HTTPError,
                OSError,
                SQLAlchemyError,
                sqlite3.Error,
                RuntimeError,
            ) as exc:
                return build_error_turn(
                    session_id=session_id,
                    state=prev,
                    events=events,
                    exc=exc,
                    stage=stage,
                    model=model_name,
                    dialect=adapter.dialect,
                    attempts=attempt,
                    attempt_errors=attempt_errors,
                )

            if clarification is not None:
                next_state, res = build_clarify_turn(
                    session_id=session_id,
                    prev=prev,
                    question=question,
                    clarification=clarification,
                    events=events,
                    attempts=attempt,
                )
                self.sessions[session_id] = next_state
                return res

            assert execution is not None
            source: Literal["governed", "exploratory"] = (
                "governed" if execution.compiled.track == "governed" else "exploratory"
            )
            summary = proposal.explanation or f"Returned {execution.row_count} rows."
            next_state, res = build_execution_turn(
                session_id=session_id,
                prev=prev,
                question=question,
                execution=execution,
                contract=new_contract,
                source=source,
                summary=summary,
                events=events,
                attempts=attempt,
            )
            self.sessions[session_id] = next_state
            return res

        return build_error_turn(
            session_id=session_id,
            state=prev,
            events=events,
            exc=last_validation_exc or ContractValidationError(error_feedback or "Max retries exceeded"),
            stage="plan_retry_exhausted",
            model=model_name,
            dialect=adapter.dialect,
            attempts=self.max_retries + 1,
            attempt_errors=attempt_errors,
        )
