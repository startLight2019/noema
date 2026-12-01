"""Execute a validated TurnProposal against the deterministic governed kernel."""

from __future__ import annotations

from noema.agent.schemas import TurnProposal
from noema.core.errors import ContractValidationError
from noema.core.executor import (
    QueryExecutionResult,
    ReadOnlyExecutor,
    StageObserver,
    execute_exploratory_query,
    execute_governed_query,
)
from noema.core.models import QueryContract, SemanticDomain, UserContext
from noema.core.state import ClarificationRequest, SessionQueryState, apply_contract_patch


def run_proposal(
    proposal: TurnProposal,
    state: SessionQueryState,
    domain: SemanticDomain,
    user_context: UserContext,
    adapter: ReadOnlyExecutor,
    observer: StageObserver | None = None,
) -> tuple[QueryExecutionResult | None, ClarificationRequest | None, QueryContract | None]:
    """Run clarify/patch/query/exploratory proposals and return execution artifacts."""
    if proposal.action == "clarify":
        if proposal.clarification is None:
            raise ContractValidationError("Clarify action requires a clarification payload.")
        return None, proposal.clarification, state.last_contract

    if proposal.action == "patch":
        if state.last_contract is None or proposal.patch is None:
            raise ContractValidationError("Patch requires both previous contract and patch diff.")
        merged = apply_contract_patch(state.last_contract, proposal.patch)
        res = execute_governed_query(merged, domain, user_context, adapter, observer)
        return res, None, merged

    if proposal.action == "query":
        if proposal.contract is None:
            raise ContractValidationError("Query action requires a QueryContract.")
        res = execute_governed_query(proposal.contract, domain, user_context, adapter, observer)
        return res, None, proposal.contract

    if not proposal.sql:
        raise ContractValidationError("Exploratory action requires non-empty sql.")
    res = execute_exploratory_query(
        proposal.sql, domain, user_context, adapter, observer=observer
    )
    return res, None, None
