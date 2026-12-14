"""Analysis API routes: multi-step Why root-cause investigation and glossary search."""

from __future__ import annotations

import base64
import os
import time
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from noema.adapters.interfaces import AuthProvider
from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder
from noema.core.analytics import build_xlsx_workbook_bytes
from noema.core.doc_parser import extract_text_from_document_bytes
from noema.core.doc_sanitizer import sanitize_uploaded_markdown
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.executor import execute_governed_query
from noema.core.models import QueryContract
from noema.core.verifier import AnalysisClaim, verify_analysis_claims
from noema.core.why_engine import WhyInvestigationRequest, investigate_why
from noema.sandbox import SandboxPolicy, run_analysis_code


class DocExtractRequest(BaseModel):
    """Extract and sanitize .docx/.md/.txt document bytes sent as base64."""

    filename: str = Field(min_length=1)
    content_base64: str = Field(min_length=1)


class ExportXlsxRequest(BaseModel):
    """Export tabular query result rows and audit notes as an XLSX download."""

    title: str = "noema_report"
    question: str = ""
    columns: list[str] = Field(min_length=1)
    rows: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)
    sql: str = ""
    track: str = ""
    snapshot_hash: str = ""


class SandboxAnalysisRequest(BaseModel):
    """Run isolated Python analysis against an RLS-protected governed snapshot."""

    contract: QueryContract
    code: str = Field(min_length=1)
    claims: list[AnalysisClaim] = Field(default_factory=list)


def build_analysis_router(
    holder: RuntimeHolder, resolver: AuthProvider, auth: AuthDeps | None = None
) -> APIRouter:
    """Create APIRouter exposing Why attribution and Markdown glossary search."""
    active_auth = auth or make_auth_deps(holder, resolver)
    user_dep = [Depends(active_auth.require_user)]
    router = APIRouter(prefix="/api/v1", tags=["analysis"])

    @router.post("/analysis/why", dependencies=user_dep)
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

    @router.get("/docs/search", dependencies=user_dep)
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

    @router.post("/export/xlsx", dependencies=user_dep)
    def export_query_xlsx(payload: ExportXlsxRequest, request: Request) -> Response:
        user_context = resolver.authenticate(request.headers)
        meta = {
            "提问": payload.question or payload.title,
            "查询轨道": payload.track or "-",
            "执行 SQL": payload.sql or "-",
            "快照 Hash": payload.snapshot_hash or "-",
            "操作角色": ", ".join(user_context.roles) or user_context.user_id,
            "导出时间": datetime.now(UTC).isoformat(),
        }
        blob = build_xlsx_workbook_bytes(
            payload.columns,
            payload.rows,
            title=payload.title or "Noema Report",
            metadata=meta,
        )
        encoded = quote(f"{payload.title[:40] or 'noema_report'}.xlsx")
        holder.audit_store.record({
            "user_id": user_context.user_id,
            "roles": user_context.roles,
            "action": "export_xlsx",
            "dataset": payload.title[:40],
            "track": payload.track,
            "sql_text": payload.sql,
            "row_count": len(payload.rows),
            "status": "ok",
            "snapshot_hash": payload.snapshot_hash,
        })
        return Response(
            content=blob,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename=\"noema_report.xlsx\"; filename*=UTF-8''{encoded}"},
        )

    @router.post("/analysis/sandbox", dependencies=user_dep)
    def run_sandboxed_analysis(payload: SandboxAnalysisRequest, request: Request) -> dict[str, Any]:
        user_context = resolver.authenticate(request.headers)
        started = time.perf_counter()
        try:
            exec_res = execute_governed_query(payload.contract, holder.domain, user_context, holder.adapter)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ContractValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        env_mode: Literal["production", "development"] = (
            "development" if os.environ.get("NOEMA_SANDBOX_ENV", "production").strip().lower() == "development" else "production"
        )
        allow_local = os.environ.get("NOEMA_SANDBOX_ALLOW_LOCAL_DEV", "").strip().lower() in ("1", "true", "yes")
        policy = SandboxPolicy(env=env_mode, allow_local_dev=allow_local)
        try:
            sb_res = run_analysis_code(payload.code, exec_res.rows, policy=policy)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        totals = sb_res.output.get("totals") if isinstance(sb_res.output.get("totals"), dict) else {}
        verification = (
            verify_analysis_claims(exec_res.rows, totals, payload.claims).model_dump(mode="json")
            if payload.claims
            else None
        )
        holder.audit_store.record({
            "user_id": user_context.user_id,
            "roles": user_context.roles,
            "action": "sandbox",
            "dataset": payload.contract.dataset,
            "track": sb_res.mode,
            "sql_text": exec_res.compiled.sql,
            "row_policies": exec_res.compiled.applied_row_policies,
            "row_count": exec_res.row_count,
            "status": "ok" if sb_res.ok else "failed",
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "snapshot_hash": exec_res.snapshot_hash,
        })
        return {
            "snapshot_hash": exec_res.snapshot_hash,
            "row_count": exec_res.row_count,
            "sandbox": sb_res.model_dump(mode="json"),
            "verification": verification,
        }

    @router.post("/docs/extract", dependencies=[Depends(active_auth.require_admin)])
    def extract_and_sanitize_doc(payload: DocExtractRequest) -> dict[str, Any]:
        try:
            raw = base64.b64decode(payload.content_base64, validate=True)
            extracted = extract_text_from_document_bytes(payload.filename, raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"文档解析失败：{exc}") from exc
        san = sanitize_uploaded_markdown(extracted, filename=payload.filename)
        return {
            "filename": payload.filename,
            "text": san.cleaned_text,
            "blocked_patterns": list(san.blocked_patterns),
            "warnings": list(san.warnings),
        }

    return router
