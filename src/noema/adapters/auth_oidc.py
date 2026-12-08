"""OIDC / OAuth2 RS256/ES256 JWKS AuthProvider registered via entry_points."""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt

from noema.adapters.auth_jwt import (
    apply_embed_restrictions,
    build_context_from_roles,
    decode_hs256_jwt,
    extract_bearer_or_embed_token,
)
from noema.adapters.interfaces import AuthProvider
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.agent.llm import _should_trust_env
from noema.core.errors import PermissionDeniedError
from noema.core.models import UserContext

logger = logging.getLogger("noema.auth.oidc")


@dataclass(frozen=True)
class OidcConfig:
    """Configuration for OpenID Connect discovery, JWKS caching, and role mapping."""

    issuer: str
    audience: str = ""
    jwks_uri: str = ""
    roles_claim: str = "roles"
    role_map: Mapping[str, str] = field(default_factory=dict)
    default_role: str = "GUEST_VIEWER"
    workspace_claim: str = "workspace_id"
    jwks_ttl_seconds: float = 300.0
    clock_skew_seconds: int = 30
    algorithms: tuple[str, ...] = ("RS256", "ES256")


def _extract_claim_path(claims: Mapping[str, Any], path: str) -> Any:
    current: Any = claims
    for seg in path.split("."):
        if not isinstance(current, Mapping) or seg not in current:
            return None
        current = current[seg]
    return current


class OidcAuthProvider(AuthProvider):
    """Verify OIDC ID/Access JWTs against JWKS and map claims to Noema RBAC roles."""

    def __init__(
        self,
        store: SqliteRoleAuthStore,
        config: OidcConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        static_jwks: Mapping[str, Any] | None = None,
        embed_jwt_secret: str = "",
        embed_fallback_secrets: Sequence[str] = (),
    ) -> None:
        self.store = store
        self.config = config
        self._transport = transport
        self._static_jwks = dict(static_jwks) if static_jwks is not None else None
        self._embed_jwt_secret = embed_jwt_secret
        self._embed_fallback_secrets = tuple(s for s in embed_fallback_secrets if s)
        self._resolved_jwks_uri = config.jwks_uri.strip()
        self._keys_by_kid: dict[str, Any] = {}
        self._all_keys: list[Any] = []
        self._jwks_fetched_at = 0.0

    @property
    def jwt_secret(self) -> str:
        return self._embed_jwt_secret

    @property
    def fallback_secrets(self) -> tuple[str, ...]:
        return self._embed_fallback_secrets

    def _http_get_json(self, url: str) -> dict[str, Any]:
        with httpx.Client(
            timeout=10.0,
            trust_env=_should_trust_env(url),
            transport=self._transport,
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return dict(resp.json())

    def _ensure_jwks_uri(self) -> str:
        if not self._resolved_jwks_uri:
            disc_url = f"{self.config.issuer.rstrip('/')}/.well-known/openid-configuration"
            meta = self._http_get_json(disc_url)
            uri = str(meta.get("jwks_uri") or "").strip()
            if not uri:
                raise PermissionDeniedError("OIDC discovery 文档缺少 jwks_uri。")
            self._resolved_jwks_uri = uri
        return self._resolved_jwks_uri

    def _load_jwks(self, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and self._all_keys and now - self._jwks_fetched_at < self.config.jwks_ttl_seconds:
            return
        raw_jwks = self._static_jwks if self._static_jwks is not None else self._http_get_json(
            self._ensure_jwks_uri()
        )
        by_kid: dict[str, Any] = {}
        all_keys: list[Any] = []
        for entry in raw_jwks.get("keys") or []:
            jwk = jwt.PyJWK.from_dict(entry)
            all_keys.append(jwk.key)
            if entry.get("kid"):
                by_kid[str(entry["kid"])] = jwk.key
        if not all_keys:
            raise PermissionDeniedError("OIDC JWKS 未返回任何可用验签公钥。")
        self._keys_by_kid = by_kid
        self._all_keys = all_keys
        self._jwks_fetched_at = now

    def _resolve_signing_key(self, kid: str | None) -> Any:
        self._load_jwks(force=False)
        if kid:
            if kid not in self._keys_by_kid and self._static_jwks is None:
                self._load_jwks(force=True)
            if kid in self._keys_by_kid:
                return self._keys_by_kid[kid]
            raise PermissionDeniedError(f"未找到匹配的 OIDC 公钥 kid={kid!r}。")
        if len(self._all_keys) == 1:
            return self._all_keys[0]
        raise PermissionDeniedError("OIDC Token 缺少 kid 头且 JWKS 存在多把密钥。")

    def decode_token(self, token: str) -> dict[str, Any]:
        """Verify either a restricted HS256 embed JWT or an OIDC asymmetric JWT."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise PermissionDeniedError("无效的 JWT 头部结构。") from exc

        alg = str(header.get("alg") or "")
        if alg == "HS256" and self._embed_jwt_secret:
            claims = decode_hs256_jwt(
                token, self._embed_jwt_secret, fallback_secrets=self._embed_fallback_secrets
            )
            if claims.get("token_type") != "embed":
                raise PermissionDeniedError("OIDC 模式下仅接受受限 embed HS256 令牌。")
            return claims

        if alg not in self.config.algorithms:
            raise PermissionDeniedError(f"不支持的 OIDC 签名算法：{alg!r}")

        try:
            key = self._resolve_signing_key(header.get("kid"))
            options = {"verify_aud": bool(self.config.audience)}
            decoded = jwt.decode(
                token,
                key,
                algorithms=list(self.config.algorithms),
                issuer=self.config.issuer,
                audience=self.config.audience or None,
                leeway=self.config.clock_skew_seconds,
                options=options,
            )
        except PermissionDeniedError:
            raise
        except (jwt.PyJWTError, httpx.HTTPError, ValueError) as exc:
            raise PermissionDeniedError(f"OIDC Token 验签失败：{exc}") from exc
        return dict(decoded)

    def _map_roles(self, claims: Mapping[str, Any]) -> list[str]:
        raw = _extract_claim_path(claims, self.config.roles_claim)
        items = list(raw) if isinstance(raw, (list, tuple, set)) else ([raw] if raw else [])
        mapped: list[str] = []
        for entry in items:
            ext = str(entry).strip()
            if not ext:
                continue
            target = self.config.role_map.get(ext, ext)
            if self.store.get_role(target) is not None and target not in mapped:
                mapped.append(target)
        return mapped or [self.config.default_role]

    def authenticate(self, headers: Mapping[str, str]) -> UserContext:
        token = extract_bearer_or_embed_token(headers)
        if not token:
            raise PermissionDeniedError("OIDC 认证要求提供有效的 Authorization: Bearer <token>。")
        claims = self.decode_token(token)
        if claims.get("token_type") == "refresh":
            raise PermissionDeniedError("Refresh Token 不能直接访问业务接口。")
        user_id = str(claims.get("sub") or claims.get("preferred_username") or claims.get("email") or "").strip()
        if not user_id:
            raise PermissionDeniedError("OIDC Token 缺少 sub 用户标识。")
        if claims.get("token_type") == "embed":
            raw_roles = claims.get("roles") or []
            role_list = [str(r) for r in raw_roles] if isinstance(raw_roles, list) else [str(raw_roles)]
            ctx = build_context_from_roles(self.store, user_id, role_list)
            return apply_embed_restrictions(ctx, claims, headers)
        return build_context_from_roles(self.store, user_id, self._map_roles(claims))


def build_oidc_auth_provider(role_store: SqliteRoleAuthStore) -> OidcAuthProvider:
    """Entry-point factory building an OidcAuthProvider from NOEMA_OIDC_* env vars."""
    issuer = os.environ.get("NOEMA_OIDC_ISSUER", "").strip()
    if not issuer:
        raise ValueError("启用 OIDC 插件必须设置 NOEMA_OIDC_ISSUER。")
    raw_map = os.environ.get("NOEMA_OIDC_ROLE_MAP", "").strip()
    role_map: dict[str, str] = {}
    if raw_map:
        parsed = json.loads(raw_map)
        if not isinstance(parsed, dict):
            raise ValueError("NOEMA_OIDC_ROLE_MAP 必须是 JSON 对象字符串。")
        role_map = {str(k): str(v) for k, v in parsed.items()}

    embed_secret = os.environ.get("NOEMA_JWT_SECRET", "").strip() or secrets.token_hex(32)
    prev_raw = os.environ.get("NOEMA_JWT_PREVIOUS_SECRETS", "")
    prev_secrets = tuple(s.strip() for s in prev_raw.split(",") if s.strip())
    cfg = OidcConfig(
        issuer=issuer,
        audience=os.environ.get("NOEMA_OIDC_AUDIENCE", "").strip(),
        jwks_uri=os.environ.get("NOEMA_OIDC_JWKS_URI", "").strip(),
        roles_claim=os.environ.get("NOEMA_OIDC_ROLES_CLAIM", "roles").strip() or "roles",
        role_map=role_map,
        default_role=os.environ.get("NOEMA_OIDC_DEFAULT_ROLE", "GUEST_VIEWER").strip() or "GUEST_VIEWER",
    )
    return OidcAuthProvider(
        role_store,
        cfg,
        embed_jwt_secret=embed_secret,
        embed_fallback_secrets=prev_secrets,
    )
