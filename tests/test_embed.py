"""Tests for embedded distribution: restricted embed JWT, /embed.js, /embed SPA, and RLS."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from noema.adapters.auth_jwt import CompositeAuthProvider, encode_embed_jwt, encode_hs256_jwt
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.app import create_app
from noema.core.semantic import load_semantic_domain
from noema.server import SqliteDemoAdapter

_ROOT = Path(__file__).resolve().parents[1]
_DEMO_YAML = _ROOT / "examples" / "demo" / "sales_domain.yaml"


def _make_app(tmp_path: Path, *, auth_mode: str = "dev", web_dist: Path | None = None):
    domain = load_semantic_domain(_DEMO_YAML)
    role_store = SqliteRoleAuthStore(str(tmp_path / "roles.db"), domain=domain)
    secret = "embed-test-secret-32-bytes-long!!"
    auth = CompositeAuthProvider(role_store, auth_mode=auth_mode, jwt_secret=secret)  # type: ignore[arg-type]
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        auth_provider=auth,
        role_store=role_store,
        auth_mode=auth_mode,  # type: ignore[arg-type]
        jwt_secret=secret,
        web_dist_dir=web_dist,
    )
    return app, secret


def test_embed_token_issue_verify_and_rls_enforcement(tmp_path: Path) -> None:
    app, secret = _make_app(tmp_path, auth_mode="jwt")
    client = TestClient(app)
    admin_tok = encode_hs256_jwt({"sub": "admin_1", "roles": ["ADMIN"]}, secret)

    # Non-admin cannot issue embed tokens
    analyst_tok = encode_hs256_jwt({"sub": "a1", "roles": ["REGIONAL_ANALYST"]}, secret)
    denied = client.post(
        "/api/v1/embed/tokens",
        headers={"Authorization": f"Bearer {analyst_tok}"},
        json={"roles": ["REGIONAL_ANALYST"]},
    )
    assert denied.status_code == 403

    # Unknown role or dataset rejected cleanly
    bad_role = client.post(
        "/api/v1/embed/tokens",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"roles": ["NO_SUCH_ROLE"]},
    )
    assert bad_role.status_code == 400
    bad_ds = client.post(
        "/api/v1/embed/tokens",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"roles": ["ADMIN"], "allowed_datasets": ["ghost_ds"]},
    )
    assert bad_ds.status_code == 400

    # Admin issues a restricted REGIONAL_ANALYST embed token
    issued = client.post(
        "/api/v1/embed/tokens",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "user_id": "portal_user_1",
            "roles": ["REGIONAL_ANALYST"],
            "allowed_datasets": ["sales_order"],
            "ttl_seconds": 1800,
            "allowed_origins": ["https://portal.example.com"],
            "theme": "dark",
            "title": 'Sales & "BI" <Portal>',
        },
    )
    assert issued.status_code == 200
    body = issued.json()
    embed_tok = body["token"]
    assert "/embed?" in body["embed_url"]
    assert "<iframe src=" in body["iframe_html"]
    assert "&quot;" in body["iframe_html"]  # XSS-safe attribute escaping
    assert "embed.js" in body["script_snippet"]

    # Verify endpoint requires an actual token and returns scoped metadata
    assert client.get("/api/v1/embed/verify").status_code == 401
    ver = client.get(
        "/api/v1/embed/verify",
        headers={"Authorization": f"Bearer {embed_tok}", "Origin": "https://portal.example.com"},
    )
    assert ver.status_code == 200
    ver_json = ver.json()
    assert ver_json["valid"] is True
    assert ver_json["token_type"] == "embed"
    assert ver_json["user_id"] == "portal_user_1"
    assert ver_json["allow_exploratory_sql"] is False
    assert ver_json["allowed_datasets"] == ["sales_order"]

    # Query via embed token enforces REGIONAL_ANALYST RLS (only 华东)
    q_res = client.post(
        "/api/v1/query/contract",
        headers={"X-Embed-Token": embed_tok, "Origin": "https://portal.example.com"},
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
    )
    assert q_res.status_code == 200
    assert [r["region"] for r in q_res.json()["rows"]] == ["华东"]

    # Streaming query works directly with embed token without login
    s_res = client.post(
        "/api/v1/query/stream",
        headers={"Authorization": f"Bearer {embed_tok}", "Origin": "https://portal.example.com"},
        json={"session_id": "emb-s1", "question": "各大区成交额"},
    )
    assert s_res.status_code == 200
    assert "event: RUN_FINISHED" in s_res.text

    # Mismatched origin is blocked
    bad_origin = client.get(
        "/api/v1/embed/verify",
        headers={"Authorization": f"Bearer {embed_tok}", "Origin": "https://evil.example.org"},
    )
    assert bad_origin.status_code == 403


def test_embed_token_cannot_escalate_or_reissue(tmp_path: Path) -> None:
    app, secret = _make_app(tmp_path, auth_mode="dev")
    client = TestClient(app)

    # Even when bound to ADMIN, embed token forcibly disables exploratory SQL and narrows datasets
    admin_embed = encode_embed_jwt(
        "emb_admin", ["ADMIN"], secret, allowed_datasets=["sales_order"]
    )
    ver = client.get("/api/v1/embed/verify", headers={"Authorization": f"Bearer {admin_embed}"})
    assert ver.status_code == 200
    assert ver.json()["allow_exploratory_sql"] is False
    assert ver.json()["allowed_datasets"] == ["sales_order"]

    # Embed token is forbidden from issuing new embed tokens
    reissue = client.post(
        "/api/v1/embed/tokens",
        headers={"Authorization": f"Bearer {admin_embed}"},
        json={"roles": ["REGIONAL_ANALYST"]},
    )
    assert reissue.status_code == 403

    # Embed token bound to GUEST_VIEWER cannot widen allowed_datasets via token claims
    guest_embed = encode_embed_jwt(
        "emb_guest", ["GUEST_VIEWER"], secret, allowed_datasets=["sales_order"]
    )
    guest_ver = client.get("/api/v1/embed/verify", headers={"Authorization": f"Bearer {guest_embed}"})
    assert guest_ver.status_code == 200
    assert guest_ver.json()["allowed_datasets"] == []

    # Expired or tampered embed token fails with 403
    expired = encode_embed_jwt("emb_exp", ["REGIONAL_ANALYST"], secret, ttl_seconds=-5)
    assert (
        client.get("/api/v1/embed/verify", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/embed/verify", headers={"Authorization": f"Bearer {admin_embed}tampered"}
        ).status_code
        == 403
    )


def test_embed_js_and_spa_route_with_csp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body>Noema Embed</body></html>", encoding="utf-8")
    monkeypatch.setenv("NOEMA_EMBED_FRAME_ANCESTORS", "'self' https://app.example.com")

    app, _ = _make_app(tmp_path, auth_mode="dev", web_dist=dist)
    client = TestClient(app)

    js_resp = client.get("/embed.js")
    assert js_resp.status_code == 200
    assert "application/javascript" in js_resp.headers["content-type"]
    assert "NoemaEmbed" in js_resp.text
    assert "openFloating" in js_resp.text

    page_resp = client.get("/embed")
    assert page_resp.status_code == 200
    assert "Noema Embed" in page_resp.text
    assert page_resp.headers.get("content-security-policy") == "frame-ancestors 'self' https://app.example.com"
