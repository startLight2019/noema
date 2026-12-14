"""Tests for enhanced Noema MCPServer tools, resources, RLS, AuditSink, and runtime CLI."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.core import (
    ColumnMask,
    MarkdownDocIndex,
    RowPolicy,
    UserContext,
    load_semantic_domain,
)
from noema.mcp import build_runtime_mcp_server, create_mcp_server
from noema.server import SqliteDemoAdapter

_ROOT = Path(__file__).resolve().parents[1]
_DEMO_YAML = _ROOT / "examples" / "demo" / "sales_domain.yaml"
_DEMO_GLOSSARY = _ROOT / "examples" / "demo" / "business_glossary.md"


def _parse_tool_json(result: Any) -> Any:
    raw = "".join(getattr(c, "text", "") for c in result.content)
    return json.loads(raw)


def test_mcp_server_all_tools_resources_rls_and_audit(tmp_path: Path) -> None:
    domain = load_semantic_domain(_DEMO_YAML)
    adapter = SqliteDemoAdapter(tmp_path / "demo.db")
    orch = NoemaOrchestrator(llm=RuleBasedDemoLlm())
    doc_index = MarkdownDocIndex.from_files([_DEMO_GLOSSARY])
    audit = SqliteAuditStore(str(tmp_path / "audit.db"))
    east_user = UserContext(
        user_id="agentscope_bot",
        roles=("REGIONAL_ANALYST",),
        allowed_datasets=frozenset({"sales_order"}),
        row_policies=(RowPolicy(dataset="sales_order", expression="region_name = '华东'"),),
        column_masks=(ColumnMask(dataset="sales_order", column="phone", action="mask_phone"),),
    )
    server = create_mcp_server(
        orchestrator=orch,
        domain=domain,
        default_user_context=east_user,
        dialect=adapter.dialect,
        adapter=adapter,
        doc_index=doc_index,
        audit_store=audit,
    )

    async def _run_all() -> dict[str, Any]:
        tools = sorted(t.name for t in await server.list_tools())
        resources = sorted(str(r.uri) for r in await server.list_resources())
        metrics_res = _parse_tool_json(await server.call_tool("list_metrics", {}))
        run_res = _parse_tool_json(
            await server.call_tool(
                "run_contract",
                {"contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]}},
            )
        )
        ask_res = _parse_tool_json(
            await server.call_tool("ask_data", {"question": "各大区成交额", "session_id": "mcp-s1"})
        )
        why_res = _parse_tool_json(
            await server.call_tool(
                "investigate_why",
                {
                    "dataset": "sales_order",
                    "metric": "gmv",
                    "base_start": "2026-01-01",
                    "base_end": "2026-01-31",
                    "current_start": "2026-02-01",
                    "current_end": "2026-02-28",
                    "candidate_dimensions": ["region", "channel"],
                },
            )
        )
        glossary_res = _parse_tool_json(
            await server.call_tool("search_glossary", {"query": "成交额", "top_k": 2})
        )
        freshness_res = _parse_tool_json(await server.call_tool("get_data_freshness", {}))
        schema_res = await server.read_resource("noema://domain/schema")
        info_res = await server.read_resource("noema://domain/info")
        return {
            "tools": tools,
            "resources": resources,
            "metrics": metrics_res,
            "run": run_res,
            "ask": ask_res,
            "why": why_res,
            "glossary": glossary_res,
            "freshness": freshness_res,
            "schema_yaml": schema_res[0].content,
            "info_json": json.loads(info_res[0].content),
        }

    out = asyncio.run(_run_all())
    assert out["tools"] == [
        "ask_data",
        "explain_contract",
        "get_data_freshness",
        "investigate_why",
        "list_metrics",
        "run_contract",
        "search_glossary",
    ]
    assert out["resources"] == ["noema://domain/info", "noema://domain/schema"]
    assert out["metrics"]["domain"] == "sales"
    assert [r["region"] for r in out["run"]["rows"]] == ["华东"]
    assert out["ask"]["status"] == "completed"
    assert [r["region"] for r in out["ask"]["execution"]["rows"]] == ["华东"]
    assert out["why"]["all_claims_verified"] is True
    assert len(out["glossary"]["hits"]) >= 1
    assert out["freshness"]["datasets"][0]["latest_ts"].startswith("2026-")
    assert "domain: sales" in out["schema_yaml"]
    assert out["info_json"]["user_id"] == "agentscope_bot"

    # All governed actions were audited
    actions = {e.action for e in audit.list_events(limit=20)}
    assert {"mcp:run_contract", "mcp:ask_data", "mcp:investigate_why"} <= actions


def test_mcp_server_blocks_unauthorized_contract_and_builds_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("NOEMA_DOMAIN_YAML", "NOEMA_DATASOURCE_URL", "NOEMA_MODE", "NOEMA_MCP_ROLE"):
        monkeypatch.delenv(var, raising=False)
    domain = load_semantic_domain(_DEMO_YAML)
    adapter = SqliteDemoAdapter(tmp_path / "demo.db")
    audit = SqliteAuditStore(str(tmp_path / "audit.db"))
    guest = UserContext(user_id="mcp_guest", roles=("GUEST_VIEWER",), allowed_datasets=frozenset())
    server = create_mcp_server(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        default_user_context=guest,
        dialect=adapter.dialect,
        adapter=adapter,
        audit_store=audit,
    )

    async def _call_denied():
        return await server.call_tool(
            "run_contract",
            {"contract": {"dataset": "sales_order", "metrics": ["gmv"]}},
        )

    with pytest.raises(ToolError, match="Access denied"):
        asyncio.run(_call_denied())
    events = audit.list_events(limit=5)
    assert events and events[0].status == "denied"

    # Runtime CLI assembler picks least-privilege role by default without crashing
    missing_env = tmp_path / ".missing.env"
    demo_srv = build_runtime_mcp_server(
        data_dir=tmp_path / "rt-demo", env_path=missing_env, workspace_mode="demo"
    )
    clean_srv = build_runtime_mcp_server(data_dir=tmp_path / "rt-clean", env_path=missing_env)

    async def _check_runtime():
        demo_info = await demo_srv.read_resource("noema://domain/info")
        clean_info = await clean_srv.read_resource("noema://domain/info")
        return json.loads(demo_info[0].content), json.loads(clean_info[0].content)

    rt_demo, rt_clean = asyncio.run(_check_runtime())
    assert rt_demo["roles"] == ["REGIONAL_ANALYST"]
    assert rt_demo["allow_exploratory_sql"] is False
    assert rt_clean["roles"] == ["GUEST_VIEWER"]
    assert rt_clean["allow_exploratory_sql"] is False
