"""Tests for Batch 1: unified RBAC, session ownership, SSRF, AES-GCM, SQLite WAL & lifecycle."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from noema.adapters.auth_jwt import (
    CompositeAuthProvider,
    encode_embed_jwt,
    encode_hs256_jwt,
)
from noema.adapters.net_guard import validate_outbound_url
from noema.adapters.notifications import WebhookNotifier
from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.adapters.storage.crypto import _legacy_keystream, decrypt_secret, encrypt_secret
from noema.adapters.storage.session_store import SqliteSessionStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.agent.schemas import TurnResult
from noema.api.app import create_app
from noema.core.models import SemanticDomain, TimeRange, UserContext
from noema.core.pulse import PulseRule, evaluate_pulse_rule
from noema.core.semantic import load_semantic_domain
from noema.core.state import BoundedSessionCache, SessionQueryState
from noema.demo_presets import SqliteDemoAdapter


def _sales_domain() -> SemanticDomain:
    root = Path(__file__).resolve().parents[1]
    return load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")


def _jwt_app(tmp_path: Path) -> tuple[object, str]:
    domain = _sales_domain()
    secret = "hardening-test-jwt-secret-key-32bytes"
    role_store = SqliteRoleAuthStore(str(tmp_path / "roles.db"), domain=domain)
    auth = CompositeAuthProvider(role_store, auth_mode="jwt", jwt_secret=secret)
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        role_store=role_store,
        session_store=SqliteSessionStore(str(tmp_path / "sessions.db")),
        audit_store=SqliteAuditStore(str(tmp_path / "audit.db")),
        auth_provider=auth,
        auth_mode="jwt",
        jwt_secret=secret,
        workspace_mode="demo",
    )
    return app, secret


def test_admin_endpoints_block_unauthenticated_non_admin_and_embed_tokens(tmp_path: Path) -> None:
    app, secret = _jwt_app(tmp_path)
    client = TestClient(app)  # type: ignore[arg-type]

    analyst_tok = encode_hs256_jwt({"sub": "alice", "roles": ["REGIONAL_ANALYST"]}, secret)
    admin_tok = encode_hs256_jwt({"sub": "boss", "roles": ["ADMIN"]}, secret)
    embed_admin_tok = encode_embed_jwt(
        "emb_boss", ["ADMIN"], secret, allowed_datasets=["sales_order"]
    )

    # /api/v1/domain/metrics requires auth in JWT mode, allows embed tokens, blocks anonymous
    assert client.get("/api/v1/domain/metrics").status_code == 403
    assert (
        client.get(
            "/api/v1/domain/metrics", headers={"Authorization": f"Bearer {embed_admin_tok}"}
        ).status_code
        == 200
    )

    admin_routes: list[tuple[str, str, dict[str, object] | None]] = [
        ("GET", "/api/v1/policies/roles", None),
        ("GET", "/api/v1/studio/datasources", None),
        ("GET", "/api/v1/models/configs", None),
        ("POST", "/api/v1/harness/run", None),
        ("POST", "/api/v1/workspace/demo/enable", None),
        ("GET", "/api/v1/system/logs", None),
        ("GET", "/api/v1/audit/logs", None),
        ("GET", "/api/v1/semantic/yaml", None),
        ("POST", "/api/v1/pulse/scheduler", {"enabled": False, "interval_seconds": 60}),
        (
            "POST",
            "/api/v1/docs/extract",
            {"filename": "note.txt", "content_base64": "aGVsbG8="},
        ),
    ]

    for method, path, body in admin_routes:
        assert client.request(method, path, json=body).status_code == 403, f"anon allowed {path}"
        assert (
            client.request(
                method,
                path,
                headers={"Authorization": f"Bearer {analyst_tok}"},
                json=body,
            ).status_code
            == 403
        ), f"analyst allowed {path}"
        assert (
            client.request(
                method,
                path,
                headers={"Authorization": f"Bearer {embed_admin_tok}"},
                json=body,
            ).status_code
            == 403
        ), f"embed admin allowed {path}"

    assert (
        client.get(
            "/api/v1/policies/roles", headers={"Authorization": f"Bearer {admin_tok}"}
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/system/logs", headers={"Authorization": f"Bearer {admin_tok}"}
        ).status_code
        == 200
    )


def test_session_ownership_isolation_and_sqlite_migration(tmp_path: Path) -> None:
    # Legacy SQLite table without owner_user_id migrates cleanly on open
    legacy_db = tmp_path / "legacy_sessions.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute(
        """
        CREATE TABLE chat_sessions (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            is_pinned INTEGER NOT NULL DEFAULT 0,
            state_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO chat_sessions VALUES (?, ?, 0, ?, ?)",
        ("s-legacy", "历史会话", SessionQueryState(session_id="s-legacy").model_dump_json(), "2026-01-01"),
    )
    conn.commit()
    conn.close()

    migrated = SqliteSessionStore(str(legacy_db))
    rows = migrated.list_sessions()
    assert len(rows) == 1
    assert rows[0].owner_user_id == "dev_user"
    migrated.close()

    app, secret = _jwt_app(tmp_path)
    client = TestClient(app)  # type: ignore[arg-type]
    alice_tok = encode_hs256_jwt({"sub": "alice", "roles": ["REGIONAL_ANALYST"]}, secret)
    bob_tok = encode_hs256_jwt({"sub": "bob", "roles": ["REGIONAL_ANALYST"]}, secret)
    admin_tok = encode_hs256_jwt({"sub": "admin_1", "roles": ["ADMIN"]}, secret)

    with client.stream(
        "POST",
        "/api/v1/query/stream",
        headers={"Authorization": f"Bearer {alice_tok}"},
        json={"session_id": "s-alice", "question": "各大区成交额"},
    ) as resp:
        assert resp.status_code == 200
        _ = resp.read()

    # Bob cannot list, inspect, rename, delete, or overwrite Alice's session
    assert client.get("/api/v1/sessions", headers={"Authorization": f"Bearer {bob_tok}"}).json() == []
    assert (
        client.get("/api/v1/sessions/s-alice", headers={"Authorization": f"Bearer {bob_tok}"}).status_code
        == 404
    )
    assert (
        client.patch(
            "/api/v1/sessions/s-alice",
            headers={"Authorization": f"Bearer {bob_tok}"},
            json={"title": "hijacked"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            "/api/v1/sessions/s-alice", headers={"Authorization": f"Bearer {bob_tok}"}
        ).status_code
        == 404
    )
    with client.stream(
        "POST",
        "/api/v1/query/stream",
        headers={"Authorization": f"Bearer {bob_tok}"},
        json={"session_id": "s-alice", "question": "试图劫持会话"},
    ) as hijack:
        body_text = hijack.read().decode("utf-8")
        assert "RUN_ERROR" in body_text
        assert "无权访问" in body_text

    # Alice still has her original 1 turn untouched
    alice_detail = client.get(
        "/api/v1/sessions/s-alice", headers={"Authorization": f"Bearer {alice_tok}"}
    )
    assert alice_detail.status_code == 200
    assert len(alice_detail.json()["turns"]) == 1

    # Admin can inspect all sessions
    admin_list = client.get(
        "/api/v1/sessions", headers={"Authorization": f"Bearer {admin_tok}"}
    ).json()
    assert [s["id"] for s in admin_list] == ["s-alice"]


def test_ssrf_guard_blocks_metadata_and_private_egress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Always blocked even when NOEMA_BLOCK_PRIVATE_EGRESS is unset
    for bad in (
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/computeMetadata/v1",
        "http://[::]/admin",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            validate_outbound_url(bad)

    with pytest.raises(ValueError):
        validate_outbound_url("http://127.0.0.1:8080/hook", block_private=True)
    with pytest.raises(ValueError):
        validate_outbound_url("http://10.0.0.1/hook", block_private=True)
    with pytest.raises(ValueError):
        validate_outbound_url("https://service.local/v1", block_private=True)

    domain = _sales_domain()
    adapter = SqliteDemoAdapter(tmp_path / "demo.db")
    admin = UserContext(user_id="admin", roles=("ADMIN",), allow_exploratory_sql=True)
    rule = PulseRule(
        id="r1",
        name="渠道监控",
        dataset="sales_order",
        metric="gmv",
        base_period=TimeRange(start=date(2026, 1, 1), end=date(2026, 2, 28)),
        current_period=TimeRange(start=date(2026, 3, 1), end=date(2026, 4, 30)),
        threshold_pct=0.05,
    )
    alert = evaluate_pulse_rule(rule, domain, admin, adapter)
    called = False

    def fail_if_called(req: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    notifier = WebhookNotifier(
        "http://169.254.169.254/latest/meta-data",
        transport=httpx.MockTransport(fail_if_called),
    )
    with pytest.raises(ValueError):
        notifier.send(alert)
    assert called is False

    app, secret = _jwt_app(tmp_path)
    client = TestClient(app)  # type: ignore[arg-type]
    admin_tok = encode_hs256_jwt({"sub": "boss", "roles": ["ADMIN"]}, secret)
    monkeypatch.setenv("NOEMA_BLOCK_PRIVATE_EGRESS", "true")

    model_res = client.post(
        "/api/v1/models/configs",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "name": "evil",
            "base_url": "http://127.0.0.1:11434/v1",
            "api_key": "sk-test",
            "model": "qwen",
            "test_connection": False,
        },
    )
    assert model_res.status_code == 400

    pulse_res = client.post(
        "/api/v1/pulse/scheduler",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "enabled": True,
            "interval_seconds": 60,
            "webhook_url": "http://10.0.0.5/hook",
        },
    )
    assert pulse_res.status_code == 400


def test_aes_gcm_crypto_roundtrip_and_v1_backward_compat() -> None:
    master_key = hashlib.sha256(b"test-master-key").digest()
    secret = "mysql+pymysql://reader:P@ssw0rd!@db.internal:3306/analytics"
    token_v2 = encrypt_secret(secret, master_key)
    assert token_v2.startswith("enc:v2:")
    assert decrypt_secret(token_v2, master_key) == secret

    # Tampered ciphertext fails integrity verification
    tampered = token_v2[:-2] + ("00" if not token_v2.endswith("00") else "ff")
    with pytest.raises(ValueError):
        decrypt_secret(tampered, master_key)

    # Legacy enc:v1 token still decrypts cleanly
    nonce = secrets.token_bytes(16)
    data = secret.encode("utf-8")
    enc_key = hashlib.sha256(master_key + b"enc").digest()
    mac_key = hashlib.sha256(master_key + b"mac").digest()
    cipher = bytes(a ^ b for a, b in zip(data, _legacy_keystream(enc_key, nonce, len(data)), strict=True))
    tag = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    token_v1 = f"enc:v1:{nonce.hex()}:{cipher.hex()}:{tag.hex()}"
    assert decrypt_secret(token_v1, master_key) == secret


def test_sqlite_wal_concurrent_writes_and_bounded_session_cache(tmp_path: Path) -> None:
    sess_db = tmp_path / "concurrent_sessions.db"
    audit_db = tmp_path / "concurrent_audit.db"
    sess_store = SqliteSessionStore(str(sess_db))
    audit_store = SqliteAuditStore(str(audit_db))

    mode_row = sess_store._conn.execute("PRAGMA journal_mode").fetchone()
    assert str(mode_row[0]).lower() == "wal"

    def worker(idx: int) -> None:
        state = SessionQueryState(session_id=f"s-{idx}", turn_count=1, last_question=f"q-{idx}")
        turn = TurnResult(
            session_id=f"s-{idx}",
            source="governed",
            status="completed",
            summary=f"ok-{idx}",
            state=state,
        )
        sess_store.save_turn(f"s-{idx}", f"q-{idx}", turn, owner_user_id=f"u-{idx % 3}")
        audit_store.record({"user_id": f"u-{idx % 3}", "action": "query", "row_count": idx})
        _ = sess_store.list_sessions(limit=20)
        _ = audit_store.list_events(limit=20)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(32)))

    assert len(sess_store.list_sessions(limit=100)) == 32
    assert len(audit_store.list_events(limit=100)) == 32
    sess_store.close()
    audit_store.close()

    cache = BoundedSessionCache(max_size=3)
    cache["s1"] = SessionQueryState(session_id="s1")
    cache["s2"] = SessionQueryState(session_id="s2")
    cache["s3"] = SessionQueryState(session_id="s3")
    _ = cache.get("s1")  # Refresh s1 so s2 becomes least recently used
    cache["s4"] = SessionQueryState(session_id="s4")
    assert list(cache.keys()) == ["s3", "s1", "s4"]


def test_cors_and_lifespan_graceful_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOEMA_CORS_ORIGINS", "https://portal.example.com")
    app, _secret = _jwt_app(tmp_path)
    with TestClient(app) as client:  # type: ignore[arg-type]
        pre = client.options(
            "/health",
            headers={
                "Origin": "https://portal.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert pre.status_code == 200
        assert pre.headers.get("access-control-allow-origin") == "https://portal.example.com"
