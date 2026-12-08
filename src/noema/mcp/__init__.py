"""Model Context Protocol (MCP) server exposing Noema metrics and governed queries."""

from noema.mcp.runtime import build_runtime_mcp_server
from noema.mcp.server import create_mcp_server

__all__ = ["build_runtime_mcp_server", "create_mcp_server"]
