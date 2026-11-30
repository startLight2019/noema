"""FastAPI application exposing AG-UI streaming, zero-LLM pills, governance, and Web UI."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from noema.adapters.interfaces import AuthProvider
from noema.adapters.storage.board_store import SqliteBoardStore
from noema.adapters.storage.sqlite_store import SqliteGovernanceStore
from noema.agent.diagnostics import TraceRecord, TraceRecorder, classify_error, new_trace_id
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.routes_a2a import build_a2a_router
from noema.api.routes_analysis import build_analysis_router
from noema.api.routes_governance import build_governance_router
from noema.api.routes_pulse_board import build_pulse_board_router
from noema.api.runtime import RuntimeHolder
from noema.core.compiler import compile_governed
from noema.core.doc_search import MarkdownDocIndex
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.executor import ReadOnlyExecutor, execute_governed_query
from noema.core.models import QueryContract, SemanticDomain, UserContext
from noema.core.state import SessionQueryState


class StreamQueryRequest(BaseModel):
    """Request payload for natural-language streaming queries."""

    session_id: str = Field(default="default", min_length=1)
    question: str = Field(min_length=1)


class _DefaultDevAuthProvider(AuthProvider):
    def authenticate(self, headers: object) -> UserContext:
        user_id = "dev_user"
        if hasattr(headers, "get"):
            user_id = str(headers.get("x-user-id") or "dev_user")
        return UserContext(
            user_id=user_id,
            roles=("ADMIN",),
            allowed_datasets=None,
            allow_exploratory_sql=True,
        )


def _format_sse(event_type: str, payload: dict[str, object]) -> str:
    data = json.dumps({"type": event_type, "payload": payload}, ensure_ascii=False, default=str)
    return f"event: {event_type}\ndata: {data}\n\n"


def _mount_web_dist(app: FastAPI, web_dist_dir: Path | None) -> None:
    dist = web_dist_dir or (Path(__file__).resolve().parents[3] / "web" / "dist")
    index_file = dist / "index.html"
    if not index_file.exists():
        return
    assets_dir = dist / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web-assets")

    @app.get("/", include_in_schema=False)
    def serve_spa_index() -> FileResponse:
        return FileResponse(index_file)


def create_app(
    *,
    orchestrator: NoemaOrchestrator,
    domain: SemanticDomain,
    adapter: ReadOnlyExecutor,
    auth_provider: AuthProvider | None = None,
    store: SqliteGovernanceStore | None = None,
    board_store: SqliteBoardStore | None = None,
    doc_index: MarkdownDocIndex | None = None,
    web_dist_dir: Path | None = None,
    llm_mode: Literal["llm", "demo"] = "demo",
    available_models: list[str] | None = None,
    active_model: str = "RuleBasedDemoLlm",
    trace_recorder: TraceRecorder | None = None,
    datasource_label: str = "sqlite · demo_sales.db",
) -> FastAPI:
    """Create FastAPI app with AG-UI SSE, Query Pills, governance routes, and static SPA."""
    app = FastAPI(title="Noema Data Agent API", version="0.4.0")
    resolver = auth_provider or _DefaultDevAuthProvider()
    gov_store = store or SqliteGovernanceStore(":memory:")
    b_store = board_store or SqliteBoardStore(":memory:")
    holder = RuntimeHolder(
        orchestrator=orchestrator,
        domain=domain,
        adapter=adapter,
        store=gov_store,
        board_store=b_store,
        doc_index=doc_index or MarkdownDocIndex(),
        llm_mode=llm_mode,
        available_models=list(available_models or []),
        active_model=active_model,
        trace_recorder=trace_recorder or TraceRecorder(),
        datasource_label=datasource_label,
    )
    app.state.holder = holder

    @app.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "domain": holder.domain.domain,
            "llm_mode": holder.llm_mode,
            "active_model": holder.active_model,
            "dialect": holder.adapter.dialect,
            "datasource": holder.datasource_label,
        }

    @app.get("/api/v1/domain/metrics")
    def list_domain_metrics() -> dict[str, object]:
        return holder.domain.model_dump(mode="json")

    @app.post("/api/v1/query/stream")
    def stream_query(payload: StreamQueryRequest, request: Request) -> StreamingResponse:
        user_context = resolver.authenticate(request.headers)
        started = time.perf_counter()
        turn = holder.orchestrator.handle_turn(
            session_id=payload.session_id,
            question=payload.question,
            domain=holder.domain,
            user_context=user_context,
            adapter=holder.adapter,
        )
        duration_ms = int((time.perf_counter() - started) * 1000)
        trace_id = turn.error_detail.trace_id if turn.error_detail else new_trace_id()
        holder.trace_recorder.record(
            TraceRecord(
                trace_id=trace_id,
                timestamp=datetime.now(UTC).isoformat(),
                session_id=payload.session_id,
                question=payload.question,
                status=turn.status,
                source=turn.source,
                model=holder.active_model,
                dialect=holder.adapter.dialect,
                duration_ms=duration_ms,
                sql=turn.execution.compiled.sql if turn.execution else "",
                error_detail=turn.error_detail,
            )
        )

        def event_generator() -> Iterator[str]:
            for event in turn.events:
                if event.type == "RUN_FINISHED" and turn.execution is not None:
                    doc_hits = holder.doc_index.search(payload.question, top_k=2)
                    citations = [
                        {
                            "source": h.chunk.source,
                            "heading": h.chunk.heading,
                            "content": h.chunk.content,
                            "score": h.score,
                        }
                        for h in doc_hits
                    ]
                    snapshot_payload: dict[str, object] = {
                        "name": "result_snapshot",
                        "session_id": turn.session_id,
                        "question": payload.question,
                        "source": turn.source,
                        "summary": turn.summary,
                        "doc_citations": citations,
                        "contract": (
                            turn.state.last_contract.model_dump(mode="json")
                            if turn.state.last_contract
                            else None
                        ),
                        **turn.execution.model_dump(mode="json"),
                    }
                    yield _format_sse("CUSTOM", snapshot_payload)
                yield _format_sse(event.type, event.payload)

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @app.post("/api/v1/query/contract")
    def execute_contract_direct(contract: QueryContract, request: Request) -> dict[str, object]:
        """Execute a QueryContract directly without calling an LLM (for interactive Query Pills)."""
        user_context = resolver.authenticate(request.headers)
        session_id = (request.headers.get("x-session-id") or "").strip()
        started = time.perf_counter()
        try:
            compile_governed(contract, holder.domain, user_context, dialect=holder.adapter.dialect)
            result = execute_governed_query(contract, holder.domain, user_context, holder.adapter)
        except PermissionDeniedError as exc:
            detail = classify_error(
                exc,
                trace_id=new_trace_id(),
                stage="contract_direct",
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
                    status="denied",
                    source="error",
                    model="QueryPills",
                    dialect=holder.adapter.dialect,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    error_detail=detail,
                )
            )
            raise HTTPException(status_code=403, detail=detail.summary) from exc
        except ContractValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            detail = classify_error(
                exc,
                trace_id=new_trace_id(),
                stage="db_execute",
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
                    status="failed",
                    source="error",
                    model="QueryPills",
                    dialect=holder.adapter.dialect,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    error_detail=detail,
                )
            )
            raise HTTPException(status_code=500, detail=detail.summary) from exc

        if session_id:
            prev = holder.orchestrator.get_state(session_id)
            holder.orchestrator.sessions[session_id] = SessionQueryState(
                session_id=session_id,
                turn_count=prev.turn_count + 1,
                last_question=prev.last_question or "交互胶囊/下钻查询",
                last_track="governed",
                last_contract=contract,
                last_snapshot_hash=result.snapshot_hash,
                pending_clarification=None,
            )
        return result.model_dump(mode="json")

    app.include_router(build_governance_router(holder))
    app.include_router(build_analysis_router(holder, resolver))
    app.include_router(build_pulse_board_router(holder, resolver))
    app.include_router(build_a2a_router(holder, resolver))
    _mount_web_dist(app, web_dist_dir)
    return app
