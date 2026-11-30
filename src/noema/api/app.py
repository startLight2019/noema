"""FastAPI application exposing AG-UI streaming queries and zero-LLM contract execution."""

from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from noema.adapters.interfaces import AuthProvider
from noema.agent.orchestrator import NoemaOrchestrator
from noema.core.compiler import compile_governed
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.executor import ReadOnlyExecutor, execute_governed_query
from noema.core.models import QueryContract, SemanticDomain, UserContext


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


def create_app(
    *,
    orchestrator: NoemaOrchestrator,
    domain: SemanticDomain,
    adapter: ReadOnlyExecutor,
    auth_provider: AuthProvider | None = None,
) -> FastAPI:
    """Create a FastAPI app with AG-UI SSE streaming and zero-LLM contract execution."""
    app = FastAPI(title="Noema Data Agent API", version="0.1.0")
    resolver = auth_provider or _DefaultDevAuthProvider()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "domain": domain.domain}

    @app.get("/api/v1/domain/metrics")
    def list_domain_metrics() -> dict[str, object]:
        return domain.model_dump(mode="json")

    @app.post("/api/v1/query/stream")
    def stream_query(payload: StreamQueryRequest, request: Request) -> StreamingResponse:
        user_context = resolver.authenticate(request.headers)
        turn = orchestrator.handle_turn(
            session_id=payload.session_id,
            question=payload.question,
            domain=domain,
            user_context=user_context,
            adapter=adapter,
        )

        def event_generator() -> Iterator[str]:
            for event in turn.events:
                yield _format_sse(event.type, event.payload)

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @app.post("/api/v1/query/contract")
    def execute_contract_direct(contract: QueryContract, request: Request) -> dict[str, object]:
        """Execute a QueryContract directly without calling an LLM (for interactive Query Pills)."""
        user_context = resolver.authenticate(request.headers)
        try:
            # Compile check ensures contract validity before execution.
            compile_governed(contract, domain, user_context, dialect=adapter.dialect)
            result = execute_governed_query(contract, domain, user_context, adapter)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ContractValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return result.model_dump(mode="json")

    return app
