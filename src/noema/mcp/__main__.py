"""CLI entrypoint to serve Noema over MCP (stdio, streamable-http, or sse)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from noema.mcp.runtime import build_runtime_mcp_server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run Noema Governed MCP Server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http", "sse"),
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8089, help="HTTP bind port (default: 8089)")
    parser.add_argument(
        "--stateless-http",
        action="store_true",
        help="Use stateless streamable HTTP (recommended for AgentScope HttpStatelessClient)",
    )
    parser.add_argument("--role", default=None, help="Bind Noema role ID (default: least privilege)")
    parser.add_argument("--user-id", default="mcp_agent", help="Caller user_id recorded in audits")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override Noema data directory")
    parser.add_argument("--env-file", type=Path, default=None, help="Override .env file path")
    args = parser.parse_args(argv)

    # Direct all logs to stderr so stdio JSON-RPC frames on stdout remain uncorrupted
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        force=True,
    )
    server = build_runtime_mcp_server(
        data_dir=args.data_dir,
        env_path=args.env_file,
        role_id=args.role,
        user_id=args.user_id,
    )
    if args.transport == "streamable-http":
        server.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            stateless_http=args.stateless_http,
        )
    elif args.transport == "sse":
        server.run(transport="sse", host=args.host, port=args.port)
    else:
        server.run(transport="stdio")


if __name__ == "__main__":
    main()
