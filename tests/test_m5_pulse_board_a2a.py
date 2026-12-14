"""M5 tests covering Pulse anomaly detection, webhooks, Bento live board, and A2A protocol."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from noema.adapters.notifications import WebhookNotifier
from noema.core import (
    PulseRule,
    RowPolicy,
    TimeRange,
    UserContext,
    evaluate_pulse_rule,
    load_semantic_domain,
)
from noema.server import SqliteDemoAdapter, build_runtime_app

ROOT = Path(__file__).resolve().parent.parent
DEMO_YAML = ROOT / "examples" / "demo" / "sales_domain.yaml"


def test_pulse_rule_detects_spike_drop_and_enforces_rls(tmp_path: Path) -> None:
    domain = load_semantic_domain(DEMO_YAML)
    adapter = SqliteDemoAdapter(tmp_path / "pulse.db")
    admin = UserContext(user_id="admin", roles=("ADMIN",), allowed_datasets=None)

    base = TimeRange(start=date(2026, 1, 1), end=date(2026, 2, 28))
    curr = TimeRange(start=date(2026, 3, 1), end=date(2026, 4, 30))

    # Overall GMV: 7900 -> 12600 (+59.5%), threshold 20% => critical + why_report
    spike_rule = PulseRule(
        id="r-spike",
        name="GMV 大幅波动",
        dataset="sales_order",
        metric="gmv",
        base_period=base,
        current_period=curr,
        threshold_pct=0.20,
        direction="any",
    )
    alert = evaluate_pulse_rule(spike_rule, domain, admin, adapter)
    assert alert.triggered is True
    assert alert.severity == "critical"
    assert alert.why_report is not None
    assert alert.why_report.all_claims_verified is True
    assert "GMV 大幅波动" in alert.markdown_brief

    # High threshold 80% => not triggered
    calm_rule = spike_rule.model_copy(update={"id": "r-calm", "threshold_pct": 0.80})
    calm_alert = evaluate_pulse_rule(calm_rule, domain, admin, adapter)
    assert calm_alert.triggered is False
    assert calm_alert.severity == "info"
    assert calm_alert.why_report is None

    # East region user with direction="drop": 5600 -> 4500 (-19.6%) => warning
    east = UserContext(
        user_id="east",
        allowed_datasets=frozenset({"sales_order"}),
        row_policies=(RowPolicy(dataset="sales_order", expression="region_name = '华东'"),),
    )
    drop_rule = spike_rule.model_copy(
        update={"id": "r-drop", "threshold_pct": 0.15, "direction": "drop"}
    )
    east_alert = evaluate_pulse_rule(drop_rule, domain, east, adapter)
    assert east_alert.triggered is True
    assert east_alert.severity == "warning"
    assert east_alert.overall.delta == -1100.0


def test_webhook_notifier_formats_wecom_feishu_and_generic(tmp_path: Path) -> None:
    domain = load_semantic_domain(DEMO_YAML)
    adapter = SqliteDemoAdapter(tmp_path / "wh.db")
    admin = UserContext(user_id="admin", roles=("ADMIN",), allowed_datasets=None)
    rule = PulseRule(
        id="r1",
        name="渠道监控",
        dataset="sales_order",
        metric="gmv",
        base_period=TimeRange(start=date(2026, 1, 1), end=date(2026, 2, 28)),
        current_period=TimeRange(start=date(2026, 3, 1), end=date(2026, 4, 30)),
        threshold_pct=0.10,
    )
    alert = evaluate_pulse_rule(rule, domain, admin, adapter)
    sent_bodies: list[dict[str, object]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        sent_bodies.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(200, json={"errcode": 0})

    transport = httpx.MockTransport(handler)
    for channel in ("wecom", "feishu", "generic"):
        notifier = WebhookNotifier(
            "https://hooks.example.invalid/bot",
            channel=channel,
            transport=transport,
        )
        res = notifier.send(alert)
        assert res["ok"] is True

    assert sent_bodies[0]["msgtype"] == "markdown"
    assert sent_bodies[1]["msg_type"] == "text"
    assert sent_bodies[2]["rule_id"] == "r1"


def test_bento_board_pulse_routes_and_a2a_protocol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("NOEMA_LLM_API_KEY", "NOEMA_LLM_BASE_URL", "NOEMA_LLM_MODEL", "NOEMA_LLM_MODELS"):
        monkeypatch.delenv(var, raising=False)
    app = build_runtime_app(
        data_dir=tmp_path,
        env_path=tmp_path / ".missing.env",
        workspace_mode="demo",
    )
    client = TestClient(app)

    # 1. Bento Board: pin, list live data, delete
    pin_resp = client.post(
        "/api/v1/board/cards",
        json={
            "id": "card-region",
            "title": "大区成交额活卡片",
            "contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
        },
    )
    assert pin_resp.status_code == 200
    cards = client.get("/api/v1/board/cards?live=true").json()
    assert len(cards) == 1
    assert cards[0]["execution"]["row_count"] == 4

    del_resp = client.delete("/api/v1/board/cards/card-region")
    assert del_resp.status_code == 200
    assert client.get("/api/v1/board/cards").json() == []

    # 2. Pulse default rule exists & evaluates cleanly
    rules = client.get("/api/v1/pulse/rules").json()
    assert len(rules) >= 1
    run_resp = client.post("/api/v1/pulse/run", json={})
    assert run_resp.status_code == 200
    alerts = run_resp.json()["alerts"]
    assert alerts[0]["triggered"] is True
    assert alerts[0]["why_report"]["all_claims_verified"] is True

    # 3. A2A Agent Card & JSON-RPC tasks/send (completed + input-required)
    card_resp = client.get("/.well-known/agent.json")
    assert card_resp.status_code == 200
    card = card_resp.json()
    assert card["name"] == "Noema"
    assert len(card["skills"]) == 3

    a2a_ok = client.post(
        "/a2a/tasks/send",
        json={
            "jsonrpc": "2.0",
            "id": "rpc-1",
            "method": "tasks/send",
            "params": {
                "id": "task-1",
                "message": {"role": "user", "parts": [{"type": "text", "text": "各大区成交额"}]},
            },
        },
    )
    assert a2a_ok.status_code == 200
    assert a2a_ok.json()["result"]["status"]["state"] == "completed"

    a2a_clarify = client.post(
        "/a2a/tasks/send",
        json={
            "jsonrpc": "2.0",
            "id": "rpc-2",
            "method": "tasks/send",
            "params": {
                "id": "task-2",
                "message": {
                    "role": "user",
                    "parts": [{"type": "text", "text": "大客户上个月贡献了多少"}],
                },
            },
        },
    )
    assert a2a_clarify.status_code == 200
    assert a2a_clarify.json()["result"]["status"]["state"] == "input-required"
