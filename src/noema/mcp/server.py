"""MCPServer exposing governed Noema tools and semantic resources for external agents."""

from __future__ import annotations

import json
import time
from datetime import date
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from noema.adapters.interfaces import AuditSink
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.freshness import FreshnessCache
from noema.core.compiler import compile_governed
from noema.core.doc_search import MarkdownDocIndex
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.executor import ReadOnlyExecutor, execute_governed_query
from noema.core.models import Dialect, QueryContract, SemanticDomain, UserContext
from noema.core.semantic import dump_semantic_domain
from noema.core.why_engine import WhyInvestigationRequest
from noema.core.why_engine import investigate_why as run_why_engine


def _audit(
    audit_store: AuditSink | None,
    user_context: UserContext,
    *,
    action: str,
    dataset: str = "",
    track: str = "mcp",
    sql_text: str = "",
    row_policies: tuple[str, ...] = (),
    row_count: int = 0,
    status: str = "ok",
    duration_ms: int = 0,
    snapshot_hash: str = "",
) -> None:
    if audit_store is None:
        return
    audit_store.record({
        "user_id": user_context.user_id,
        "roles": user_context.roles,
        "action": action,
        "dataset": dataset,
        "track": track,
        "sql_text": sql_text,
        "row_policies": row_policies,
        "row_count": row_count,
        "status": status,
        "duration_ms": duration_ms,
        "snapshot_hash": snapshot_hash,
    })


def create_mcp_server(
    *,
    orchestrator: NoemaOrchestrator,
    domain: SemanticDomain,
    default_user_context: UserContext,
    dialect: Dialect,
    adapter: ReadOnlyExecutor | None = None,
    doc_index: MarkdownDocIndex | None = None,
    audit_store: AuditSink | None = None,
) -> MCPServer:
    """Create an MCPServer exposing governed data-querying tools & resources."""
    freshness = FreshnessCache(ttl_seconds=60.0)
    server = MCPServer(
        name="noema",
        instructions=(
            "Governed enterprise data agent (Noema / 格物问数). Start with list_metrics or "
            "noema://domain/schema, use run_contract / ask_data to fetch audited rows, "
            "investigate_why for additive root-cause attribution, and search_glossary for KPI rules."
        ),
    )

    @server.tool(description="List governed datasets, dimensions, and metrics in the active domain.")
    def list_metrics() -> dict[str, Any]:
        return {
            "domain": domain.domain,
            "description": domain.description,
            "datasets": [
                {
                    "name": ds.name,
                    "table": ds.table,
                    "description": ds.description,
                    "default_time_field": ds.default_time_field,
                    "dimensions": [d.name for d in ds.dimensions],
                    "dimension_details": [
                        {
                            "name": d.name,
                            "type": d.type,
                            "aliases": list(d.aliases),
                            "sample_values": list(d.sample_values),
                        }
                        for d in ds.dimensions
                    ],
                    "metrics": [
                        {"name": m.name, "label": m.label, "unit": m.unit, "additive": m.additive}
                        for m in ds.metrics
                    ],
                }
                for ds in domain.datasets
            ],
        }

    @server.tool(description="Ask a natural-language business question against governed data.")
    def ask_data(question: str, session_id: str = "mcp-default") -> dict[str, Any]:
        if adapter is None:
            raise RuntimeError("No datasource adapter configured for MCP ask_data tool.")
        started = time.perf_counter()
        turn = orchestrator.handle_turn(
            session_id=session_id,
            question=question,
            domain=domain,
            user_context=default_user_context,
            adapter=adapter,
        )
        _audit(
            audit_store,
            default_user_context,
            action="mcp:ask_data",
            dataset=turn.state.last_contract.dataset if turn.state.last_contract else "",
            track=turn.source,
            sql_text=turn.execution.compiled.sql if turn.execution else "",
            row_policies=turn.execution.compiled.applied_row_policies if turn.execution else (),
            row_count=turn.execution.row_count if turn.execution else 0,
            status=turn.status,
            duration_ms=int((time.perf_counter() - started) * 1000),
            snapshot_hash=turn.execution.snapshot_hash if turn.execution else "",
        )
        return turn.model_dump(mode="json")

    @server.tool(description="Dry-run compile a QueryContract to inspect SQL and applied row policies.")
    def explain_contract(contract: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            parsed = QueryContract.model_validate(contract)
            compiled = compile_governed(parsed, domain, default_user_context, dialect=dialect)
        except (PermissionDeniedError, ContractValidationError, ValueError) as exc:
            _audit(
                audit_store,
                default_user_context,
                action="mcp:explain_contract",
                dataset=str(contract.get("dataset") or ""),
                status="denied" if isinstance(exc, PermissionDeniedError) else "error",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
            raise ToolError(f"契约编译校验失败：{exc}") from exc
        _audit(
            audit_store,
            default_user_context,
            action="mcp:explain_contract",
            dataset=parsed.dataset,
            track=compiled.track,
            sql_text=compiled.sql,
            row_policies=compiled.applied_row_policies,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        return compiled.model_dump(mode="json")

    @server.tool(description="Execute a structured QueryContract deterministically with zero LLM cost.")
    def run_contract(contract: dict[str, Any]) -> dict[str, Any]:
        if adapter is None:
            raise RuntimeError("No datasource adapter configured for MCP run_contract tool.")
        started = time.perf_counter()
        try:
            parsed = QueryContract.model_validate(contract)
            res = execute_governed_query(parsed, domain, default_user_context, adapter)
        except (PermissionDeniedError, ContractValidationError, ValueError) as exc:
            _audit(
                audit_store,
                default_user_context,
                action="mcp:run_contract",
                dataset=str(contract.get("dataset") or ""),
                status="denied" if isinstance(exc, PermissionDeniedError) else "error",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
            raise ToolError(f"契约执行被拒绝或校验未通过：{exc}") from exc
        _audit(
            audit_store,
            default_user_context,
            action="mcp:run_contract",
            dataset=parsed.dataset,
            track=res.compiled.track,
            sql_text=res.compiled.sql,
            row_policies=res.compiled.applied_row_policies,
            row_count=res.row_count,
            duration_ms=int((time.perf_counter() - started) * 1000),
            snapshot_hash=res.snapshot_hash,
        )
        return res.model_dump(mode="json")

    @server.tool(description="Run multi-dimension additive Why attribution with verified math claims.")
    def investigate_why(
        dataset: str,
        metric: str,
        base_start: str,
        base_end: str,
        current_start: str,
        current_end: str,
        candidate_dimensions: list[str] | None = None,
    ) -> dict[str, Any]:
        if adapter is None:
            raise RuntimeError("No datasource adapter configured for MCP investigate_why tool.")
        started = time.perf_counter()
        try:
            req = WhyInvestigationRequest(
                dataset=dataset,
                metric=metric,
                base_period={"start": date.fromisoformat(base_start), "end": date.fromisoformat(base_end)},
                current_period={"start": date.fromisoformat(current_start), "end": date.fromisoformat(current_end)},
                candidate_dimensions=tuple(candidate_dimensions or ()),
            )
            report = run_why_engine(req, domain, default_user_context, adapter)
        except (PermissionDeniedError, ContractValidationError, ValueError) as exc:
            _audit(
                audit_store,
                default_user_context,
                action="mcp:investigate_why",
                dataset=dataset,
                status="denied" if isinstance(exc, PermissionDeniedError) else "error",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
            raise ToolError(f"归因调查失败：{exc}") from exc
        _audit(
            audit_store,
            default_user_context,
            action="mcp:investigate_why",
            dataset=dataset,
            track="why",
            row_count=len(report.breakdowns),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        return report.model_dump(mode="json")

    @server.tool(description="Search mounted business glossary and metric policy Markdown documents.")
    def search_glossary(query: str, top_k: int = 3) -> dict[str, Any]:
        if doc_index is None:
            return {"query": query, "hits": []}
        hits = doc_index.search(query, top_k=max(1, min(top_k, 10)))
        return {
            "query": query,
            "hits": [
                {
                    "source": hit.chunk.source,
                    "heading": hit.chunk.heading,
                    "content": hit.chunk.content,
                    "score": hit.score,
                }
                for hit in hits
            ],
        }

    @server.tool(description="Probe latest physical data timestamp per dataset via governed gateway.")
    def get_data_freshness() -> dict[str, Any]:
        if adapter is None:
            raise RuntimeError("No datasource adapter configured for MCP get_data_freshness tool.")
        return {
            "domain": domain.domain,
            "datasets": freshness.get_or_probe(domain, default_user_context, dialect, adapter),
        }

    @server.resource(
        "noema://domain/schema",
        name="domain_schema",
        mime_type="text/yaml",
        description="Active governed SemanticDomain YAML specification",
    )
    def read_domain_schema() -> str:
        return dump_semantic_domain(domain)

    @server.resource(
        "noema://domain/info",
        name="domain_info",
        mime_type="application/json",
        description="Active domain, dialect, and caller permission boundary",
    )
    def read_domain_info() -> str:
        return json.dumps(
            {
                "domain": domain.domain,
                "dialect": dialect,
                "datasets": [d.name for d in domain.datasets],
                "user_id": default_user_context.user_id,
                "roles": list(default_user_context.roles),
                "allowed_datasets": (
                    sorted(default_user_context.allowed_datasets)
                    if default_user_context.allowed_datasets is not None
                    else None
                ),
                "allow_exploratory_sql": default_user_context.allow_exploratory_sql,
            },
            ensure_ascii=False,
        )

    return server
