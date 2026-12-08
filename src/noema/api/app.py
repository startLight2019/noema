"""FastAPI application exposing AG-UI streaming, zero-LLM pills, governance, and Web UI."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from noema.adapters.interfaces import AuditSink, AuthProvider
from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.auth_store import DynamicRoleAuthProvider, SqliteRoleAuthStore
from noema.adapters.storage.board_store import SqliteBoardStore
from noema.adapters.storage.datasource_store import SqliteDatasourceStore
from noema.adapters.storage.llm_store import SqliteLlmStore
from noema.adapters.storage.session_store import SqliteSessionStore
from noema.adapters.storage.sqlite_store import SqliteGovernanceStore
from noema.agent.diagnostics import TraceRecord, TraceRecorder, classify_error, new_trace_id
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.metrics import metrics
from noema.api.pulse_scheduler import PulseScheduler
from noema.api.routes_a2a import build_a2a_router
from noema.api.routes_analysis import build_analysis_router
from noema.api.routes_governance import build_governance_router
from noema.api.routes_harness import build_harness_router
from noema.api.routes_im_bot import build_im_bot_router
from noema.api.routes_models import build_models_router
from noema.api.routes_policies import build_policies_router
from noema.api.routes_pulse_board import build_pulse_board_router
from noema.api.routes_sessions import build_sessions_router
from noema.api.routes_studio import build_studio_router
from noema.api.routes_studio_db import build_studio_db_router
from noema.api.runtime import RuntimeHolder
from noema.api.runtime_logs import install_runtime_logging
from noema.api.streaming import stream_turn
from noema.core.compiler import compile_governed
from noema.core.doc_search import MarkdownDocIndex
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.executor import ReadOnlyExecutor, execute_governed_query
from noema.core.models import QueryContract, SemanticDomain
from noema.core.state import SessionQueryState


class StreamQueryRequest(BaseModel):
    """Request payload for natural-language streaming queries."""

    session_id: str = Field(default="default", min_length=1)
    question: str = Field(min_length=1)


def _stream_then_finish(iterator, finish):
    try:
        yield from iterator
    finally:
        finish()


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

    @app.get("/favicon.ico", include_in_schema=False)
    def serve_favicon() -> Response:
        return Response(status_code=204)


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
    role_store: SqliteRoleAuthStore | None = None,
    datasource_store: SqliteDatasourceStore | None = None,
    llm_store: SqliteLlmStore | None = None,
    env_llm_configs: dict[str, tuple[str, str]] | None = None,
    session_store: SqliteSessionStore | None = None,
    audit_store: AuditSink | None = None,
    auth_mode: Literal["dev", "jwt"] = "dev",
) -> FastAPI:
    """Create FastAPI app with AG-UI SSE, Query Pills, governance routes, and static SPA."""
    app = FastAPI(title="Noema Data Agent API", version="0.4.0")
    gov_store = store or SqliteGovernanceStore(":memory:")
    b_store = board_store or SqliteBoardStore(":memory:")
    r_store = role_store or SqliteRoleAuthStore(":memory:", domain=domain)
    ds_store = datasource_store or SqliteDatasourceStore(":memory:")
    m_store = llm_store or SqliteLlmStore(":memory:")
    s_store = session_store or SqliteSessionStore(":memory:")
    a_store = audit_store or SqliteAuditStore(":memory:")
    resolver = auth_provider or DynamicRoleAuthProvider(r_store)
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
        role_store=r_store,
        datasource_store=ds_store,
        llm_store=m_store,
        env_llm_configs=dict(env_llm_configs or {}),
        session_store=s_store,
        audit_store=a_store,
        auth_mode=auth_mode,
    )
    holder.pulse_scheduler = PulseScheduler(holder)
    app.state.holder = holder

    @app.exception_handler(PermissionDeniedError)
    def handle_permission_denied(_request: Request, exc: PermissionDeniedError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    def _enforce_rate_limit(user_context: Any) -> None:
        if not holder.rate_limiter.allow(user_context.user_id):
            metrics.inc("noema_rate_limit_rejections_total")
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试。")

    def _authenticate(request: Request) -> Any:
        return resolver.authenticate(request.headers)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "domain": holder.domain.domain,
            "llm_mode": holder.llm_mode,
            "active_model": holder.active_model,
            "dialect": holder.adapter.dialect,
            "datasource": holder.datasource_label,
            "auth_mode": holder.auth_mode,
        }

    @app.get("/api/v1/domain/metrics")
    def list_domain_metrics() -> dict[str, object]:
        return holder.domain.model_dump(mode="json")

    @app.post("/api/v1/query/stream")
    def stream_query(payload: StreamQueryRequest, request: Request) -> StreamingResponse:
        user_context = _authenticate(request)
        _enforce_rate_limit(user_context)
        started = time.perf_counter()
        metrics.inc("noema_queries_total", {"track": "stream"})

        def _finish() -> None:
            metrics.observe_duration("stream", time.perf_counter() - started)

        return StreamingResponse(
            _stream_then_finish(stream_turn(holder, user_context, payload.session_id, payload.question), _finish),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/v1/query/contract")
    def execute_contract_direct(contract: QueryContract, request: Request) -> dict[str, object]:
        """Execute a QueryContract directly without calling an LLM (for interactive Query Pills)."""
        user_context = _authenticate(request)
        _enforce_rate_limit(user_context)
        session_id = (request.headers.get("x-session-id") or "").strip()
        started = time.perf_counter()
        metrics.inc("noema_queries_total", {"track": "contract"})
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
            next_state = SessionQueryState(
                session_id=session_id,
                turn_count=prev.turn_count + 1,
                last_question=prev.last_question or "交互胶囊/下钻查询",
                last_track="governed",
                last_contract=contract,
                last_snapshot_hash=result.snapshot_hash,
                pending_clarification=None,
            )
            holder.orchestrator.sessions[session_id] = next_state
            holder.session_store.update_session_state(session_id, next_state)
        holder.audit_store.record({
            "user_id": user_context.user_id,
            "roles": user_context.roles,
            "action": "contract_direct",
            "dataset": contract.dataset,
            "track": result.compiled.track,
            "sql_text": result.compiled.sql,
            "row_policies": result.compiled.applied_row_policies,
            "row_count": result.row_count,
            "status": "ok",
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "snapshot_hash": result.snapshot_hash,
        })
        metrics.observe_duration("contract", time.perf_counter() - started)
        return result.model_dump(mode="json")

    @app.get("/api/v1/datasource/freshness")
    def datasource_freshness(request: Request) -> list[dict[str, object]]:
        """Latest physical data timestamp per dataset (TTL-cached, governed gateway)."""
        user_context = _authenticate(request)
        return holder.freshness_cache.get_or_probe(
            holder.domain, user_context, holder.adapter.dialect, holder.adapter
        )

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics() -> Response:
        return Response(content=metrics.render(), media_type="text/plain; version=0.0.4")

    install_runtime_logging(app)
    app.include_router(build_governance_router(holder))
    app.include_router(build_models_router(holder))
    app.include_router(build_analysis_router(holder, resolver))
    app.include_router(build_pulse_board_router(holder, resolver))
    app.include_router(build_a2a_router(holder, resolver))
    app.include_router(build_studio_router(holder))
    app.include_router(build_studio_db_router(holder))
    app.include_router(build_policies_router(holder))
    app.include_router(build_sessions_router(holder))
    app.include_router(build_harness_router(holder))
    app.include_router(build_im_bot_router(holder))
    _mount_web_dist(app, web_dist_dir)
    return app
