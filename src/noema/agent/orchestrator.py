"""Explicit state machine orchestrator with AG-UI events and bounded retry."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import ValidationError

from noema.agent.llm import LlmClient
from noema.agent.schemas import AgUiEvent, TurnProposal, TurnResult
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


def _build_prompts(
    question: str,
    domain: SemanticDomain,
    state: SessionQueryState,
    knowledge: InMemoryKnowledgeStore,
    error_feedback: str | None,
) -> tuple[str, str]:
    system_prompt = (
        "You are Noema, a contract-first Data Agent planner. Return strictly one JSON object "
        "matching TurnProposal(action: query|patch|exploratory|clarify, contract, patch, sql, "
        "clarification, explanation). Prefer governed query or follow-up patch over exploratory SQL. "
        "If the question is ambiguous, return action='clarify' with structured options."
    )
    examples = [
        {"question": ex.question, "contract": ex.contract.model_dump(mode="json")}
        for ex in knowledge.retrieve_examples(question, top_k=3)
    ]
    user_payload = {
        "question": question,
        "domain": domain.model_dump(mode="json"),
        "session_state": state.model_dump(mode="json"),
        "golden_examples": examples,
        "previous_error": error_feedback,
    }
    return system_prompt, json.dumps(user_payload, ensure_ascii=False)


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
        events: list[AgUiEvent] = [
            AgUiEvent(type="RUN_STARTED", payload={"session_id": session_id, "question": question})
        ]

        asset = self.knowledge.match_trusted_asset(question)
        if asset is not None:
            events.append(AgUiEvent(type="STEP_STARTED", payload={"step": "trusted_asset"}))
            try:
                execution = execute_governed_query(asset.contract, domain, user_context, adapter)
            except PermissionDeniedError as exc:
                events.append(AgUiEvent(type="RUN_ERROR", payload={"error": str(exc)}))
                return TurnResult(
                    session_id=session_id,
                    status="denied",
                    source="error",
                    state=prev,
                    events=tuple(events),
                    summary=str(exc),
                    attempts=0,
                )
            next_state = SessionQueryState(
                session_id=session_id,
                turn_count=prev.turn_count + 1,
                last_question=question,
                last_track="governed",
                last_contract=asset.contract,
                last_snapshot_hash=execution.snapshot_hash,
            )
            self.sessions[session_id] = next_state
            events.extend([
                AgUiEvent(type="STEP_FINISHED", payload={"step": "trusted_asset"}),
                AgUiEvent(type="STATE_SNAPSHOT", payload=next_state.model_dump(mode="json")),
                AgUiEvent(
                    type="CUSTOM",
                    payload={
                        "name": "evidence",
                        "source": "trusted_asset",
                        "sql": execution.compiled.sql,
                        "snapshot_hash": execution.snapshot_hash,
                    },
                ),
                AgUiEvent(type="TEXT_MESSAGE_CONTENT", payload={"delta": asset.title}),
                AgUiEvent(type="RUN_FINISHED", payload={"session_id": session_id}),
            ])
            return TurnResult(
                session_id=session_id,
                status="completed",
                source="trusted_asset",
                execution=execution,
                state=next_state,
                events=tuple(events),
                summary=asset.title,
                attempts=0,
            )

        error_feedback: str | None = None
        for attempt in range(1, self.max_retries + 2):
            events.append(AgUiEvent(type="STEP_STARTED", payload={"step": "plan", "attempt": attempt}))
            sys_p, usr_p = _build_prompts(question, domain, prev, self.knowledge, error_feedback)
            try:
                raw = self.llm.complete_json(sys_p, usr_p)
                proposal = TurnProposal.model_validate(raw)
                execution, clarification, new_contract = self._run_proposal(
                    proposal, prev, domain, user_context, adapter
                )
            except PermissionDeniedError as exc:
                events.append(AgUiEvent(type="RUN_ERROR", payload={"error": str(exc)}))
                return TurnResult(
                    session_id=session_id,
                    status="denied",
                    source="error",
                    state=prev,
                    events=tuple(events),
                    summary=str(exc),
                    attempts=attempt,
                )
            except (ContractValidationError, UnsafeSqlError, ValidationError, ValueError) as exc:
                error_feedback = str(exc)
                events.append(
                    AgUiEvent(type="STEP_FINISHED", payload={"step": "plan", "error": error_feedback})
                )
                continue

            if clarification is not None:
                next_state = prev.model_copy(
                    update={"last_question": question, "pending_clarification": clarification}
                )
                self.sessions[session_id] = next_state
                events.extend([
                    AgUiEvent(type="STEP_FINISHED", payload={"step": "clarify"}),
                    AgUiEvent(
                        type="CUSTOM",
                        payload={"name": "clarification", **clarification.model_dump(mode="json")},
                    ),
                    AgUiEvent(type="RUN_FINISHED", payload={"session_id": session_id}),
                ])
                return TurnResult(
                    session_id=session_id,
                    status="clarify",
                    source="clarify",
                    clarification=clarification,
                    state=next_state,
                    events=tuple(events),
                    summary=clarification.question,
                    attempts=attempt,
                )

            assert execution is not None
            next_state = SessionQueryState(
                session_id=session_id,
                turn_count=prev.turn_count + 1,
                last_question=question,
                last_track=execution.compiled.track,
                last_contract=new_contract if new_contract is not None else prev.last_contract,
                last_snapshot_hash=execution.snapshot_hash,
                pending_clarification=None,
            )
            self.sessions[session_id] = next_state
            source: Literal["governed", "exploratory"] = (
                "governed" if execution.compiled.track == "governed" else "exploratory"
            )
            summary = proposal.explanation or f"Returned {execution.row_count} rows."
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
                AgUiEvent(type="RUN_FINISHED", payload={"session_id": session_id}),
            ])
            return TurnResult(
                session_id=session_id,
                status="completed",
                source=source,
                execution=execution,
                state=next_state,
                events=tuple(events),
                summary=summary,
                attempts=attempt,
            )

        events.append(AgUiEvent(type="RUN_ERROR", payload={"error": error_feedback or "Max retries exceeded"}))
        return TurnResult(
            session_id=session_id,
            status="failed",
            source="error",
            state=prev,
            events=tuple(events),
            summary=error_feedback or "Max retries exceeded.",
            attempts=self.max_retries + 1,
        )
