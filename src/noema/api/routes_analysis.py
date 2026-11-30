"""Analysis API routes: multi-step Why root-cause investigation and glossary search."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from noema.adapters.interfaces import AuthProvider
from noema.api.runtime import RuntimeHolder
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.why_engine import WhyInvestigationRequest, investigate_why


def build_analysis_router(holder: RuntimeHolder, resolver: AuthProvider) -> APIRouter:
    """Create APIRouter exposing Why attribution and Markdown glossary search."""
    router = APIRouter(prefix="/api/v1", tags=["analysis"])

    @router.post("/analysis/why")
    def run_why_analysis(
        payload: WhyInvestigationRequest, request: Request
    ) -> dict[str, Any]:
        user_context = resolver.authenticate(request.headers)
        try:
            report = investigate_why(payload, holder.domain, user_context, holder.adapter)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ContractValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return report.model_dump(mode="json")

    @router.get("/docs/search")
    def search_glossary_docs(
        q: str = Query(min_length=1),
        top_k: int = Query(default=3, ge=1, le=10),
    ) -> list[dict[str, Any]]:
        hits = holder.doc_index.search(q, top_k=top_k)
        return [
            {
                "source": hit.chunk.source,
                "heading": hit.chunk.heading,
                "content": hit.chunk.content,
                "score": hit.score,
            }
            for hit in hits
        ]

    return router
