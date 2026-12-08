"""Tests for OIDC RS256 JWKS auth plugin, JWT refresh, and key rotation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from noema.adapters import discover_plugins
from noema.adapters.auth_jwt import (
    CompositeAuthProvider,
    build_runtime_auth,
    decode_hs256_jwt,
    encode_embed_jwt,
    encode_hs256_jwt,
    encode_refresh_jwt,
)
from noema.adapters.auth_oidc import OidcAuthProvider, OidcConfig
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.app import create_app
from noema.core.errors import PermissionDeniedError
from noema.core.semantic import load_semantic_domain
from noema.server import SqliteDemoAdapter

_ROOT = Path(__file__).resolve().parents[1]
_DEMO_YAML = _ROOT / "examples" / "demo" / "sales_domain.yaml"


def _rsa_keypair(kid: str) -> tuple[Any, dict[str, Any]]:
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_dict = jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key(), as_dict=True)
    jwk_dict.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return priv, jwk_dict


def test_oidc_plugin_discovery_jwks_rotation_and_role_mapping(tmp_path: Path) -> None:
    assert "oidc" in discover_plugins("noema.auth_providers")
    domain = load_semantic_domain(_DEMO_YAML)
    role_store = SqliteRoleAuthStore(str(tmp_path / "roles.db"), domain=domain)

    priv1, jwk1 = _rsa_keypair("kid-1")
    priv2, jwk2 = _rsa_keypair("kid-2")
    active_keys = [jwk1]
    jwks_fetches = 0

    def oidc_handler(request: httpx.Request) -> httpx.Response:
        nonlocal jwks_fetches
        if request.url.path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={"jwks_uri": "https://idp.example.com/jwks.json"})
        if request.url.path == "/jwks.json":
            jwks_fetches += 1
            return httpx.Response(200, json={"keys": list(active_keys)})
        return httpx.Response(404)

    embed_secret = "oidc-embed-secret-32-bytes-long!"
    provider = OidcAuthProvider(
        role_store,
        OidcConfig(
            issuer="https://idp.example.com",
            audience="noema-api",
            roles_claim="realm_access.roles",
            role_map={"Sales_East": "REGIONAL_ANALYST"},
            default_role="GUEST_VIEWER",
        ),
        transport=httpx.MockTransport(oidc_handler),
        embed_jwt_secret=embed_secret,
    )

    # Valid RS256 OIDC token maps Sales_East -> REGIONAL_ANALYST (enforcing RLS)
    tok1 = jwt.encode(
        {
            "sub": "sso_alice",
            "iss": "https://idp.example.com",
            "aud": "noema-api",
            "realm_access": {"roles": ["Sales_East"]},
        },
        priv1,
        algorithm="RS256",
        headers={"kid": "kid-1"},
    )
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        auth_provider=provider,
        role_store=role_store,
        auth_mode="jwt",
        jwt_secret=embed_secret,
    )
    client = TestClient(app)

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok1}"})
    assert me.status_code == 200
    assert me.json()["user_id"] == "sso_alice"
    assert me.json()["roles"] == ["REGIONAL_ANALYST"]

    query_res = client.post(
        "/api/v1/query/contract",
        headers={"Authorization": f"Bearer {tok1}"},
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
    )
    assert query_res.status_code == 200
    assert [r["region"] for r in query_res.json()["rows"]] == ["华东"]

    # IdP rotates to kid-2: unknown kid triggers automatic JWKS refresh and verifies cleanly
    active_keys.append(jwk2)
    tok2 = jwt.encode(
        {
            "sub": "sso_bob",
            "iss": "https://idp.example.com",
            "aud": "noema-api",
            "realm_access": {"roles": ["unmapped_group"]},
        },
        priv2,
        algorithm="RS256",
        headers={"kid": "kid-2"},
    )
    me2 = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok2}"})
    assert me2.status_code == 200
    assert me2.json()["roles"] == ["GUEST_VIEWER"]
    assert jwks_fetches == 2

    # Wrong audience or issuer fails closed with 403
    bad_aud = jwt.encode(
        {"sub": "x", "iss": "https://idp.example.com", "aud": "wrong"},
        priv2,
        algorithm="RS256",
        headers={"kid": "kid-2"},
    )
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_aud}"}).status_code == 403

    # Embed HS256 token still works alongside OIDC for portal embeds
    emb = encode_embed_jwt("portal_1", ["REGIONAL_ANALYST"], embed_secret)
    assert (
        client.get("/api/v1/embed/verify", headers={"Authorization": f"Bearer {emb}"}).status_code
        == 200
    )


def test_jwt_key_rotation_refresh_and_runtime_auth_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    domain = load_semantic_domain(_DEMO_YAML)
    role_store = SqliteRoleAuthStore(str(tmp_path / "roles.db"), domain=domain)
    old_secret = "old-secret-key-before-rotation-32b"
    new_secret = "new-secret-key-after-rotation--32b"

    old_access = encode_hs256_jwt({"sub": "alice", "roles": ["ADMIN"]}, old_secret)
    old_refresh = encode_refresh_jwt("alice", ["ADMIN"], old_secret)

    # Without fallback secret, old key is rejected
    with pytest.raises(PermissionDeniedError):
        decode_hs256_jwt(old_access, new_secret)

    # With fallback secret configured, old access token verifies and refresh upgrades to new key
    auth = CompositeAuthProvider(
        role_store, auth_mode="jwt", jwt_secret=new_secret, fallback_secrets=(old_secret,)
    )
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        auth_provider=auth,
        role_store=role_store,
        auth_mode="jwt",
        jwt_secret=new_secret,
    )
    client = TestClient(app)

    # Refresh token cannot be used directly on query endpoints
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_refresh}"}).status_code
        == 403
    )

    # Exchange old-key refresh token for new-key access token
    ref_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert ref_resp.status_code == 200
    fresh_access = ref_resp.json()["access_token"]
    assert decode_hs256_jwt(fresh_access, new_secret)["sub"] == "alice"

    # build_runtime_auth fails closed on unknown plugin and activates oidc when configured
    monkeypatch.setenv("NOEMA_AUTH_PLUGIN", "unknown_plugin_xyz")
    with pytest.raises(RuntimeError):
        build_runtime_auth(role_store)

    monkeypatch.delenv("NOEMA_AUTH_PLUGIN", raising=False)
    monkeypatch.setenv("NOEMA_AUTH_MODE", "oidc")
    monkeypatch.setenv("NOEMA_OIDC_ISSUER", "https://sso.example.com")
    monkeypatch.setenv("NOEMA_OIDC_ROLE_MAP", json.dumps({"corp_admin": "ADMIN"}))
    oidc_provider, resolved_mode = build_runtime_auth(role_store)
    assert resolved_mode == "jwt"
    assert isinstance(oidc_provider, OidcAuthProvider)
