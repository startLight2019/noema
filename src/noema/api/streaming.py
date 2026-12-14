"""True streaming of one agent turn: live progress events, then the final result snapshot."""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from noema.agent.diagnostics import TraceRecord, classify_error, new_trace_id
from noema.agent.progress import ProgressReporter
from noema.agent.schemas import AgUiEvent, TurnResult
from noema.api.runtime import RuntimeHolder
from noema.core.models import QueryContract, UserContext

_KEEPALIVE_SECONDS = 15.0
_logger = logging.getLogger("noema.query")


def format_sse(event_type: str, payload: dict[str, Any]) -> str:
    """Serialize one AG-UI event into an SSE frame."""
    data = json.dumps({"type": event_type, "payload": payload}, ensure_ascii=False, default=str)
    return f"event: {event_type}\ndata: {data}\n\n"


def record_contract_error(
    holder: RuntimeHolder,
    exc: Exception,
    *,
    stage: str,
    status: str,
    session_id: str,
    contract: QueryContract,
    started: float,
) -> Any:
    """Classify and persist an error trace for direct QueryContract execution."""
    detail = classify_error(
        exc,
        trace_id=new_trace_id(),
        stage=stage,
        model="QueryPills",
        dialect=holder.adapter.dialect,
        attempts=1,
    )
    holder.trace_recorder.record(
        TraceRecord(
            trace_id=detail.trace_id,
            timestamp=detail.timestamp,
            session_id=session_id or "direct",
            question=f"[contract] {contract.dataset}:{','.join(contract.metrics)}",
            status=status,
            source="error",
            model="QueryPills",
            dialect=holder.adapter.dialect,
            duration_ms=int((time.perf_counter() - started) * 1000),
            error_detail=detail,
        )
    )
    return detail


def _citations(holder: RuntimeHolder, question: str) -> list[dict[str, Any]]:
    hits = holder.doc_index.search(question, top_k=2)
    return [
        {
            "source": h.chunk.source,
            "heading": h.chunk.heading,
            "content": h.chunk.content,
            "score": h.score,
        }
        for h in hits
    ]


def _snapshot_payload(turn: TurnResult, question: str, citations: list[dict[str, Any]]) -> dict[str, Any]:
    assert turn.execution is not None
    return {
        "name": "result_snapshot",
        "session_id": turn.session_id,
        "question": question,
        "source": turn.source,
        "summary": turn.summary,
        "doc_citations": citations,
        "suggestions": list(turn.suggested_questions),
        "contract": (
            turn.state.last_contract.model_dump(mode="json") if turn.state.last_contract else None
        ),
        **turn.execution.model_dump(mode="json"),
    }


def stream_turn(
    holder: RuntimeHolder,
    user_context: UserContext,
    session_id: str,
    question: str,
) -> Iterator[str]:
    """Run ``handle_turn`` in a worker thread and yield SSE frames as events happen."""
    _logger.info(
        "[QUERY] 收到问数 session=%s user=%s roles=%s question=%r",
        session_id,
        user_context.user_id,
        ",".join(user_context.roles),
        question,
    )
    box: queue.Queue[tuple[str, AgUiEvent | None]] = queue.Queue()
    already_sent: set[int] = set()
    outcome: dict[str, Any] = {}
    existing_session = holder.session_store.get_session_detail(session_id)
    if existing_session is not None and existing_session[0].owner_user_id != user_context.user_id:
        yield format_sse("RUN_ERROR", {"error": "会话无权访问或属于其他用户。"})
        return

    def emit(event: AgUiEvent) -> None:
        already_sent.add(id(event))
        box.put(("event", event))

    def worker() -> None:
        began = time.perf_counter()
        try:
            docs = ProgressReporter([], emit)
            docs.start("retrieve_docs", "检索业务口径与制度文档")
            outcome["citations"] = _citations(holder, question)
            hits = outcome["citations"]
            docs.done(
                "retrieve_docs",
                "命中：" + "、".join(str(c["heading"]) for c in hits) if hits else "未命中相关口径文档",
            )
            outcome["turn"] = holder.orchestrator.handle_turn(
                session_id=session_id,
                question=question,
                domain=holder.domain,
                user_context=user_context,
                adapter=holder.adapter,
                emit=emit,
            )
        except Exception as exc:  # noqa: BLE001 - surface any worker crash to the client
            outcome["error"] = exc
        finally:
            outcome["duration_ms"] = int((time.perf_counter() - began) * 1000)
            box.put(("done", None))

    threading.Thread(target=worker, daemon=True, name="noema-turn").start()

    while True:
        try:
            kind, event = box.get(timeout=_KEEPALIVE_SECONDS)
        except queue.Empty:
            yield ": keep-alive\n\n"
            continue
        if kind == "done":
            break
        assert event is not None
        yield format_sse(event.type, event.payload)

    if "error" in outcome:
        _logger.warning(
            "[QUERY] 执行失败 session=%s duration=%dms err=%s",
            session_id,
            int(outcome.get("duration_ms", 0)),
            outcome["error"],
        )
        yield format_sse("RUN_ERROR", {"error": f"服务端执行异常：{outcome['error']}"})
        return

    turn: TurnResult = outcome["turn"]
    _logger.info(
        "[QUERY] 完成 session=%s source=%s status=%s rows=%d duration=%dms",
        session_id,
        turn.source,
        turn.status,
        turn.execution.row_count if turn.execution else 0,
        int(outcome["duration_ms"]),
    )
    if turn.source != "error":
        holder.session_store.save_turn(
            session_id, question, turn, owner_user_id=user_context.user_id
        )
    holder.audit_store.record({
        "user_id": user_context.user_id,
        "roles": user_context.roles,
        "action": "query",
        "dataset": turn.state.last_contract.dataset if turn.state.last_contract else "",
        "track": turn.source,
        "sql_text": turn.execution.compiled.sql if turn.execution else "",
        "row_policies": turn.execution.compiled.applied_row_policies if turn.execution else (),
        "row_count": turn.execution.row_count if turn.execution else 0,
        "status": turn.status,
        "duration_ms": int(outcome["duration_ms"]),
        "snapshot_hash": turn.execution.snapshot_hash if turn.execution else "",
    })
    trace_id = turn.error_detail.trace_id if turn.error_detail else new_trace_id()
    holder.trace_recorder.record(
        TraceRecord(
            trace_id=trace_id,
            timestamp=datetime.now(UTC).isoformat(),
            session_id=session_id,
            question=question,
            status=turn.status,
            source=turn.source,
            model=holder.active_model,
            dialect=holder.adapter.dialect,
            duration_ms=int(outcome["duration_ms"]),
            sql=turn.execution.compiled.sql if turn.execution else "",
            error_detail=turn.error_detail,
        )
    )
    for event in turn.events:
        if id(event) in already_sent:
            continue
        if event.type == "RUN_FINISHED" and turn.execution is not None:
            yield format_sse("CUSTOM", _snapshot_payload(turn, question, outcome["citations"]))
        yield format_sse(event.type, event.payload)
