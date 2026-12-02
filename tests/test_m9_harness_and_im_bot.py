"""Tests for M9: 65-case Agent Harness, Trace-to-Feedback loop, and WeCom/Feishu IM bots."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.adapters.storage.sqlite_store import SqliteGovernanceStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.diagnostics import TraceRecorder
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.app import create_app
from noema.core.semantic import load_semantic_domain
from noema.server import SqliteDemoAdapter


def test_harness_api_and_trace_to_feedback_closing_loop(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        store=SqliteGovernanceStore(str(tmp_path / "gov.db")),
        trace_recorder=TraceRecorder(tmp_path / "traces.jsonl"),
    )
    client = TestClient(app)

    run_res = client.post("/api/v1/harness/run")
    assert run_res.status_code == 200
    body = run_res.json()
    assert body["total_cases"] == 65
    assert body["total_passed"] == 65
    assert body["security_pass_rate"] == 1.0

    # Trigger a failed/denied contract query so a Trace is recorded
    denied = client.post(
        "/api/v1/query/contract",
        headers={"x-user-role": "GUEST_VIEWER"},
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
    )
    assert denied.status_code == 403
    traces = client.get("/api/v1/debug/traces?only_errors=true").json()
    assert len(traces) == 1
    tid = traces[0]["trace_id"]

    promo = client.post(f"/api/v1/harness/traces/{tid}/to-feedback")
    assert promo.status_code == 200
    assert promo.json()["ok"] is True
    fb_list = client.get("/api/v1/feedback").json()
    assert len(fb_list) == 1
    assert tid in fb_list[0]["note"] or "Harness 错题转入" in fb_list[0]["note"]


def test_wecom_and_feishu_bidirectional_bots_enforce_rls_and_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[1]
    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    audit_store = SqliteAuditStore(str(tmp_path / "audit.db"))
    role_store = SqliteRoleAuthStore(str(tmp_path / "roles.db"), domain=domain)
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        role_store=role_store,
        audit_store=audit_store,
    )
    client = TestClient(app)
    monkeypatch.setenv("NOEMA_IM_BOT_TOKEN", "im-secret-token")

    # Wrong token is blocked
    bad = client.post(
        "/api/v1/im/wecom/callback",
        json={"userid": "u1", "text": "@Noema 各大区成交额", "token": "wrong"},
    )
    assert bad.status_code == 403

    # Valid token defaults to constrained REGIONAL_ANALYST (华东 only), never ADMIN
    ok_wc = client.post(
        "/api/v1/im/wecom/callback",
        json={"userid": "u1", "text": "@Noema 各大区成交额", "token": "im-secret-token"},
    )
    assert ok_wc.status_code == 200
    md = ok_wc.json()["markdown"]["content"]
    assert "华东" in md
    assert "华北" not in md
    assert ok_wc.json()["meta"]["roles"] == ["REGIONAL_ANALYST"]

    # Feishu URL verification handshake
    verify = client.post(
        "/api/v1/im/feishu/callback",
        json={"type": "url_verification", "challenge": "chal-xyz-123"},
    )
    assert verify.status_code == 200
    assert verify.json()["challenge"] == "chal-xyz-123"

    # Feishu event payload
    fs = client.post(
        "/api/v1/im/feishu/callback",
        json={
            "token": "im-secret-token",
            "event": {
                "sender": {"sender_id": {"user_id": "fs_u1"}},
                "message": {"content": json.dumps({"text": "@格物问数 各大区成交额"})},
            },
        },
    )
    assert fs.status_code == 200
    assert "华东" in fs.json()["content"]["text"]

    logs = client.get("/api/v1/audit/logs").json()
    actions = {item["action"] for item in logs}
    assert {"im_bot_wecom", "im_bot_feishu"} <= actions
