"""Runtime assembler for standalone Noema MCP server instances."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer

from noema.adapters.storage.auth_store import DynamicRoleAuthProvider
from noema.mcp.server import create_mcp_server
from noema.server import build_runtime_app


def build_runtime_mcp_server(
    *,
    data_dir: Path | None = None,
    env_path: Path | None = None,
    role_id: str | None = None,
    user_id: str = "mcp_agent",
    workspace_mode: Literal["clean", "demo"] | None = None,
) -> MCPServer:
    """Assemble an MCPServer wired to live Noema runtime, least-privilege role, and AuditSink."""
    app = build_runtime_app(data_dir=data_dir, env_path=env_path, workspace_mode=workspace_mode)
    holder = app.state.holder

    available_roles = {r.role_id for r in holder.role_store.list_roles()}
    default_role = "REGIONAL_ANALYST" if "REGIONAL_ANALYST" in available_roles else "GUEST_VIEWER"
    resolved_role = (role_id or os.environ.get("NOEMA_MCP_ROLE", "")).strip() or default_role
    user_ctx = DynamicRoleAuthProvider(holder.role_store).authenticate(
        {"x-user-id": user_id, "x-user-role": resolved_role}
    )
    return create_mcp_server(
        orchestrator=holder.orchestrator,
        domain=holder.domain,
        default_user_context=user_ctx,
        dialect=holder.adapter.dialect,
        adapter=holder.adapter,
        doc_index=holder.doc_index,
        audit_store=holder.audit_store,
    )
