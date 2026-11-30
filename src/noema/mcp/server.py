"""MCPServer integration exposing list_metrics, ask_data, and explain_contract tools."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from noema.agent.orchestrator import NoemaOrchestrator
from noema.core.compiler import compile_governed
from noema.core.executor import ReadOnlyExecutor
from noema.core.models import Dialect, QueryContract, SemanticDomain, UserContext


def create_mcp_server(
    *,
    orchestrator: NoemaOrchestrator,
    domain: SemanticDomain,
    default_user_context: UserContext,
    dialect: Dialect,
    adapter: ReadOnlyExecutor | None = None,
) -> MCPServer:
    """Create an MCPServer exposing governed data-querying tools for external agents."""
    server = MCPServer(
        name="noema",
        instructions=(
            "Governed enterprise data agent (Noema). Use list_metrics to inspect available "
            "metrics/dimensions, ask_data to answer natural-language questions, and "
            "explain_contract to inspect compiled SQL and row policies."
        ),
    )

    @server.tool(description="List governed datasets, dimensions, and metrics in the active domain.")
    def list_metrics() -> dict[str, Any]:
        return {
            "domain": domain.domain,
            "datasets": [
                {
                    "name": ds.name,
                    "table": ds.table,
                    "default_time_field": ds.default_time_field,
                    "dimensions": [d.name for d in ds.dimensions],
                    "metrics": [{"name": m.name, "label": m.label, "unit": m.unit} for m in ds.metrics],
                }
                for ds in domain.datasets
            ],
        }

    @server.tool(description="Ask a natural-language business question against governed data.")
    def ask_data(question: str, session_id: str = "mcp-default") -> dict[str, Any]:
        if adapter is None:
            raise RuntimeError("No datasource adapter configured for MCP ask_data tool.")
        turn = orchestrator.handle_turn(
            session_id=session_id,
            question=question,
            domain=domain,
            user_context=default_user_context,
            adapter=adapter,
        )
        return turn.model_dump(mode="json")

    @server.tool(description="Dry-run compile a QueryContract to inspect SQL and applied row policies.")
    def explain_contract(contract: dict[str, Any]) -> dict[str, Any]:
        parsed = QueryContract.model_validate(contract)
        compiled = compile_governed(parsed, domain, default_user_context, dialect=dialect)
        return compiled.model_dump(mode="json")

    return server
