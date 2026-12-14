"""Explicit state machine orchestrator with AG-UI events and bounded retry."""

from __future__ import annotations

import sqlite3
from typing import Literal

import httpx
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.llm import LlmClient, LlmGatewayError, set_retry_observer
from noema.agent.progress import Emit, ProgressReporter, stage_observer, summarize_contract
from noema.agent.prompts import build_planner_prompts
from noema.agent.proposal_runner import run_proposal
from noema.agent.schemas import AgUiEvent, TurnProposal, TurnResult
from noema.agent.turn_builders import (
    build_clarify_turn,
    build_error_turn,
    build_execution_turn,
)
from noema.core.errors import ContractValidationError, PermissionDeniedError, UnsafeSqlError
from noema.core.executor import ReadOnlyExecutor, execute_governed_query
from noema.core.models import SemanticDomain, UserContext
from noema.core.state import BoundedSessionCache, SessionQueryState
from noema.core.trusted_assets import InMemoryKnowledgeStore


class NoemaOrchestrator:
    """Turn-based orchestrator managing state diffs, RAG, retries, and AG-UI events."""

    def __init__(
        self,
        *,
        llm: LlmClient,
        knowledge: InMemoryKnowledgeStore | None = None,
        max_retries: int = 2,
        max_sessions: int = 500,
    ) -> None:
        self.llm = llm
        self.knowledge = knowledge or InMemoryKnowledgeStore()
        self.max_retries = max_retries
        self.sessions: BoundedSessionCache = BoundedSessionCache(max_size=max_sessions)

    def get_state(self, session_id: str) -> SessionQueryState:
        return self.sessions.get(session_id) or SessionQueryState(session_id=session_id)

    def _model_name(self) -> str:
        return str(getattr(self.llm, "model", type(self.llm).__name__))

    def handle_turn(
        self,
        *,
        session_id: str,
        question: str,
        domain: SemanticDomain,
        user_context: UserContext,
        adapter: ReadOnlyExecutor,
        emit: Emit | None = None,
    ) -> TurnResult:
        """Execute one conversation turn; progress events are streamed live through ``emit``."""
        started = AgUiEvent(
            type="RUN_STARTED", payload={"session_id": session_id, "question": question}
        )
        events: list[AgUiEvent] = [started]
        if emit is not None:
            emit(started)
        prog = ProgressReporter(events, emit)
        try:
            return self._run_turn(
                session_id, question, domain, user_context, adapter, events, prog
            )
        finally:
            set_retry_observer(None)

    def _run_turn(
        self,
        session_id: str,
        question: str,
        domain: SemanticDomain,
        user_context: UserContext,
        adapter: ReadOnlyExecutor,
        events: list[AgUiEvent],
        prog: ProgressReporter,
    ) -> TurnResult:
        prev = self.get_state(session_id)
        model_name = self._model_name()

        if not domain.datasets or not getattr(adapter, "is_configured", True):
            return build_error_turn(
                session_id=session_id,
                state=prev,
                events=events,
                exc=ContractValidationError(
                    "当前工作区尚未接入业务数据与语义模型，请先前往「治理台 → 数据接入与建模」连接数据库并发布模型，或点击「一键试用演示沙箱」。"
                ),
                stage="workspace_unconfigured",
                model=model_name,
                dialect=adapter.dialect,
                attempts=0,
            )
        if isinstance(self.llm, RuleBasedDemoLlm) and "sales_order" not in domain.dataset_map():
            return build_error_turn(
                session_id=session_id,
                state=prev,
                events=events,
                exc=ContractValidationError(
                    "当前尚未配置推理大模型，内置规则演示规划器仅支持销售演示沙箱；请前往「治理台 → 大模型配置」接入 OpenAI 兼容模型（如 DeepSeek / 通义千问 / OpenAI / Ollama）后再向自有数据库提问。"
                ),
                stage="llm_unconfigured",
                model=model_name,
                dialect=adapter.dialect,
                attempts=0,
            )

        prog.start("retrieve", "检索认证资产与黄金示例")
        asset = self.knowledge.match_trusted_asset(question)
        example_cnt = len(self.knowledge.retrieve_examples(question, top_k=3))
        prog.done(
            "retrieve",
            f"命中认证资产：{asset.title}" if asset is not None
            else f"未命中认证资产 · 召回相似黄金示例 {example_cnt} 条供模型参考",
        )
        if asset is not None:
            events.append(AgUiEvent(type="STEP_STARTED", payload={"step": "trusted_asset"}))
            prog.start("compile", "校验认证资产契约 · 注入行权限 · 编译 SQL")
            try:
                execution = execute_governed_query(
                    asset.contract, domain, user_context, adapter, stage_observer(prog)
                )
            except (PermissionDeniedError, SQLAlchemyError, sqlite3.Error, OSError, RuntimeError) as exc:
                prog.fail_running(str(exc))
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
            prog.note("finalize", "生成不可变快照指纹", execution.snapshot_hash[:16])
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
                domain=domain,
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
            set_retry_observer(
                lambda n, total, reason, a=attempt: prog.note(
                    f"llm_retry_{a}",
                    "模型网关瞬断，自动重试",
                    f"第 {n}/{total - 1} 次重试 · {reason}",
                    attempt=n,
                )
            )
            suffix = "" if attempt == 1 else f"（第 {attempt} 次，已带上一次的纠错反馈）"
            prog.start("plan", f"调用 {model_name} 规划查询契约{suffix}", attempt=attempt)
            try:
                raw = self.llm.complete_json(sys_p, usr_p)
                stage = "contract_validate"
                proposal = TurnProposal.model_validate(raw)
                detail = f"action={proposal.action}"
                if proposal.contract is not None:
                    detail += f" · {summarize_contract(proposal.contract)}"
                elif proposal.explanation:
                    detail += f" · {proposal.explanation[:120]}"
                prog.done("plan", detail, attempt=attempt)
                stage = "db_execute"
                if proposal.action != "clarify":
                    prog.start("compile", "校验契约与行权限 · 编译 SQL", attempt=attempt)
                execution, clarification, new_contract = run_proposal(
                    proposal, prev, domain, user_context, adapter, stage_observer(prog, attempt)
                )
            except (ContractValidationError, UnsafeSqlError, ValidationError, ValueError) as exc:
                error_feedback = str(exc)
                last_validation_exc = exc
                attempt_errors.append(f"第{attempt}次: {exc}")
                prog.fail_running(error_feedback[:200])
                prog.note(
                    f"self_correct_{attempt}",
                    "校验未通过，把错误反馈给模型自我修正",
                    error_feedback[:200],
                )
                events.append(
                    AgUiEvent(type="STEP_FINISHED", payload={"step": "plan", "error": error_feedback})
                )
                continue
            except LlmGatewayError as exc:
                prog.fail_running(exc.hint or exc.raw_error)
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
                prog.fail_running(str(exc)[:200])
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
                prog.note("clarify", "口径存在歧义，向你确认后再执行", clarification.question)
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
            prog.note("finalize", "生成不可变快照指纹", execution.snapshot_hash[:16])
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
                domain=domain,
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
