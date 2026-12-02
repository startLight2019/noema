"""Production-grade HS256 JWT authentication and dual-mode AuthProvider."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections.abc import Mapping
from typing import Any, Literal

from noema.adapters.interfaces import AuthProvider, discover_plugins
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.core.errors import PermissionDeniedError
from noema.core.models import ColumnMask, RowPolicy, UserContext

logger = logging.getLogger("noema.auth")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def encode_hs256_jwt(payload: Mapping[str, Any], secret: str, exp_seconds: int = 3600) -> str:
    """Sign a compact HS256 JWT token using Python standard library only."""
    now = int(time.time())
    claims = {"iat": now, "exp": now + exp_seconds, **dict(payload)}
    header_b64 = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    claims_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{claims_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{claims_b64}.{_b64url_encode(sig)}"


def decode_hs256_jwt(token: str, secret: str) -> dict[str, Any]:
    """Verify HS256 signature and expiration claim, returning decoded payload."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise PermissionDeniedError("无效的 Bearer Token 格式。")
    header_b64, claims_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{claims_b64}".encode("ascii")
    expected_sig = _b64url_encode(hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise PermissionDeniedError("Bearer Token 签名校验失败。")
    try:
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(claims_b64))
    except Exception as exc:
        raise PermissionDeniedError("Bearer Token 载荷解析失败。") from exc
    if header.get("alg") != "HS256":
        raise PermissionDeniedError("不支持的 Token 签名算法。")
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or time.time() > float(exp):
        raise PermissionDeniedError("Bearer Token 已过期，请重新登录。")
    if not isinstance(claims, dict):
        raise PermissionDeniedError("无效的 Token 声明结构。")
    return claims


class CompositeAuthProvider(AuthProvider):
    """Resolve UserContext from HS256 Bearer JWT (prod) or x-user-role (dev)."""

    def __init__(
        self,
        store: SqliteRoleAuthStore,
        *,
        auth_mode: Literal["dev", "jwt"] = "dev",
        jwt_secret: str = "",
    ) -> None:
        self.store = store
        self.auth_mode = auth_mode
        self.jwt_secret = jwt_secret

    def _build_context_from_roles(self, user_id: str, role_ids: list[str]) -> UserContext:
        clean_roles = tuple(r.strip() for r in role_ids if r and r.strip()) or ("GUEST_VIEWER",)
        if "ADMIN" in clean_roles and self.store.get_role("ADMIN") is not None:
            admin = self.store.get_role("ADMIN")
            assert admin is not None
            return UserContext(
                user_id=user_id,
                roles=clean_roles,
                allowed_datasets=None if admin.allowed_datasets is None else frozenset(admin.allowed_datasets),
                allow_exploratory_sql=admin.allow_exploratory_sql,
                row_policies=admin.row_policies,
                column_masks=admin.column_masks,
            )
        allowed: set[str] | None = set()
        allow_sql = False
        rows: list[RowPolicy] = []
        masks: list[ColumnMask] = []
        for rid in clean_roles:
            cfg = self.store.get_role(rid)
            if cfg is None:
                continue
            if cfg.allowed_datasets is None:
                allowed = None
            elif allowed is not None:
                allowed.update(cfg.allowed_datasets)
            allow_sql = allow_sql or cfg.allow_exploratory_sql
            rows.extend(cfg.row_policies)
            masks.extend(cfg.column_masks)
        return UserContext(
            user_id=user_id,
            roles=clean_roles,
            allowed_datasets=None if allowed is None else frozenset(allowed),
            allow_exploratory_sql=allow_sql,
            row_policies=tuple(rows),
            column_masks=tuple(masks),
        )

    def authenticate(self, headers: Mapping[str, str]) -> UserContext:
        auth_header = str(headers.get("authorization") or headers.get("Authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            if not self.jwt_secret:
                raise PermissionDeniedError("服务端未配置 NOEMA_JWT_SECRET，无法验证 Bearer Token。")
            token = auth_header[7:].strip()
            claims = decode_hs256_jwt(token, self.jwt_secret)
            user_id = str(claims.get("sub") or claims.get("user_id") or "").strip()
            if not user_id:
                raise PermissionDeniedError("Token 缺少 sub 用户标识。")
            raw_roles = claims.get("roles") or ([claims["role"]] if claims.get("role") else [])
            role_list = [str(r) for r in raw_roles] if isinstance(raw_roles, list) else [str(raw_roles)]
            return self._build_context_from_roles(user_id, role_list)

        if self.auth_mode == "jwt":
            raise PermissionDeniedError("生产模式要求提供有效的 Authorization: Bearer <token>。")

        user_id = str(headers.get("x-user-id") or "dev_user").strip() or "dev_user"
        role_id = str(headers.get("x-user-role") or "ADMIN").strip() or "ADMIN"
        return self._build_context_from_roles(user_id, [role_id])


def build_runtime_auth(role_store: SqliteRoleAuthStore) -> tuple[AuthProvider, Literal["dev", "jwt"]]:
    """Build production JWT or development header auth provider, honoring entry_points plugins."""
    raw_mode = os.environ.get("NOEMA_AUTH_MODE", "dev").strip().lower()
    auth_mode: Literal["dev", "jwt"] = "jwt" if raw_mode == "jwt" else "dev"
    plugins = discover_plugins("noema.auth_providers")
    plugin_name = os.environ.get("NOEMA_AUTH_PLUGIN", "").strip()
    if plugin_name and plugin_name in plugins:
        logger.info("已挂载外部 AuthProvider 插件: %s", plugin_name)
        return plugins[plugin_name](role_store), auth_mode

    secret = os.environ.get("NOEMA_JWT_SECRET", "").strip()
    if auth_mode == "jwt" and not secret:
        secret = secrets.token_hex(32)
        logger.warning("NOEMA_AUTH_MODE=jwt 但未设置 NOEMA_JWT_SECRET，已生成本进程临时密钥。")
    return CompositeAuthProvider(role_store, auth_mode=auth_mode, jwt_secret=secret), auth_mode
