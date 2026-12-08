"""Production-grade HS256 JWT authentication, refresh, key rotation, and embed tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections.abc import Mapping, Sequence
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


def encode_refresh_jwt(
    user_id: str,
    roles: Sequence[str],
    secret: str,
    *,
    exp_seconds: int = 7 * 86400,
    workspace_id: str = "default",
) -> str:
    """Sign a dedicated HS256 refresh JWT (rejected by normal query APIs)."""
    return encode_hs256_jwt(
        {
            "sub": user_id,
            "roles": list(roles),
            "token_type": "refresh",
            "workspace_id": workspace_id or "default",
        },
        secret,
        exp_seconds=exp_seconds,
    )


def encode_embed_jwt(
    user_id: str,
    roles: Sequence[str],
    secret: str,
    *,
    ttl_seconds: int = 3600,
    allowed_datasets: Sequence[str] | None = None,
    allowed_origins: Sequence[str] = (),
    workspace_id: str = "default",
) -> str:
    """Sign a restricted HS256 JWT dedicated to embedded no-login sessions."""
    payload: dict[str, Any] = {
        "sub": user_id,
        "roles": list(roles),
        "token_type": "embed",
        "allow_exploratory_sql": False,
        "allowed_datasets": list(allowed_datasets) if allowed_datasets is not None else None,
        "allowed_origins": [o.strip().rstrip("/") for o in allowed_origins if o and o.strip()],
        "workspace_id": workspace_id or "default",
    }
    return encode_hs256_jwt(payload, secret, exp_seconds=ttl_seconds)


def extract_bearer_or_embed_token(headers: Mapping[str, str]) -> str:
    """Extract JWT from Authorization: Bearer <tok> or X-Embed-Token header."""
    auth_header = str(headers.get("authorization") or headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return str(headers.get("x-embed-token") or headers.get("X-Embed-Token") or "").strip()


def decode_hs256_jwt(
    token: str,
    secret: str,
    *,
    fallback_secrets: Sequence[str] = (),
) -> dict[str, Any]:
    """Verify HS256 signature (supporting key rotation) and expiration claim."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise PermissionDeniedError("无效的 Bearer Token 格式。")
    header_b64, claims_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{claims_b64}".encode("ascii")
    candidates = [s for s in (secret, *fallback_secrets) if s]
    if not candidates or not any(
        hmac.compare_digest(
            sig_b64,
            _b64url_encode(hmac.new(cand.encode("utf-8"), signing_input, hashlib.sha256).digest()),
        )
        for cand in candidates
    ):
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


def refresh_access_jwt(
    refresh_token: str,
    secret: str,
    *,
    fallback_secrets: Sequence[str] = (),
    access_exp_seconds: int = 3600,
) -> tuple[str, int]:
    """Verify a refresh JWT (even if signed by a rotated key) and issue a fresh access token."""
    if not secret:
        raise PermissionDeniedError("服务端未配置签名密钥，无法刷新令牌。")
    claims = decode_hs256_jwt(refresh_token, secret, fallback_secrets=fallback_secrets)
    if claims.get("token_type") != "refresh":
        raise PermissionDeniedError("令牌类型无效：仅接受 refresh token。")
    user_id = str(claims.get("sub") or "").strip()
    if not user_id:
        raise PermissionDeniedError("Refresh Token 缺少 sub 用户标识。")
    raw_roles = claims.get("roles") or []
    roles = [str(r) for r in raw_roles] if isinstance(raw_roles, list) else [str(raw_roles)]
    new_tok = encode_hs256_jwt(
        {
            "sub": user_id,
            "roles": roles,
            "token_type": "access",
            "workspace_id": str(claims.get("workspace_id") or "default"),
        },
        secret,
        exp_seconds=access_exp_seconds,
    )
    return new_tok, int(time.time()) + access_exp_seconds


def build_context_from_roles(
    store: SqliteRoleAuthStore, user_id: str, role_ids: Sequence[str]
) -> UserContext:
    """Resolve an immutable UserContext by merging RBAC/RLS/ColumnMask configs."""
    clean_roles = tuple(r.strip() for r in role_ids if r and r.strip()) or ("GUEST_VIEWER",)
    if "ADMIN" in clean_roles and store.get_role("ADMIN") is not None:
        admin = store.get_role("ADMIN")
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
        cfg = store.get_role(rid)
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


def apply_embed_restrictions(
    ctx: UserContext, claims: Mapping[str, Any], headers: Mapping[str, str]
) -> UserContext:
    """Enforce origin check, disallow exploratory SQL, and narrow datasets for embed JWTs."""
    allowed_origins = [
        str(o).strip().rstrip("/") for o in (claims.get("allowed_origins") or []) if str(o).strip()
    ]
    origin = str(headers.get("origin") or headers.get("Origin") or "").strip().rstrip("/")
    if allowed_origins and origin and origin not in allowed_origins:
        raise PermissionDeniedError("嵌入来源域名未授权。")

    token_ds_raw = claims.get("allowed_datasets")
    allowed_ds = ctx.allowed_datasets
    if token_ds_raw is not None:
        token_ds = frozenset(str(d).strip() for d in token_ds_raw if str(d).strip())
        allowed_ds = token_ds if allowed_ds is None else (allowed_ds & token_ds)

    return ctx.model_copy(update={"allow_exploratory_sql": False, "allowed_datasets": allowed_ds})


class CompositeAuthProvider(AuthProvider):
    """Resolve UserContext from HS256 Bearer JWT (prod) or x-user-role (dev)."""

    def __init__(
        self,
        store: SqliteRoleAuthStore,
        *,
        auth_mode: Literal["dev", "jwt"] = "dev",
        jwt_secret: str = "",
        fallback_secrets: Sequence[str] = (),
    ) -> None:
        self.store = store
        self.auth_mode = auth_mode
        self.jwt_secret = jwt_secret
        self.fallback_secrets = tuple(s for s in fallback_secrets if s)

    def decode_token(self, token: str) -> dict[str, Any]:
        if not self.jwt_secret:
            raise PermissionDeniedError("服务端未配置 NOEMA_JWT_SECRET，无法验证 Bearer Token。")
        return decode_hs256_jwt(token, self.jwt_secret, fallback_secrets=self.fallback_secrets)

    def authenticate(self, headers: Mapping[str, str]) -> UserContext:
        token = extract_bearer_or_embed_token(headers)
        if token:
            claims = self.decode_token(token)
            if claims.get("token_type") == "refresh":
                raise PermissionDeniedError("Refresh Token 不能直接访问业务接口。")
            user_id = str(claims.get("sub") or claims.get("user_id") or "").strip()
            if not user_id:
                raise PermissionDeniedError("Token 缺少 sub 用户标识。")
            raw_roles = claims.get("roles") or ([claims["role"]] if claims.get("role") else [])
            role_list = [str(r) for r in raw_roles] if isinstance(raw_roles, list) else [str(raw_roles)]
            ctx = build_context_from_roles(self.store, user_id, role_list)
            if claims.get("token_type") == "embed":
                return apply_embed_restrictions(ctx, claims, headers)
            return ctx

        if self.auth_mode == "jwt":
            raise PermissionDeniedError("生产模式要求提供有效的 Authorization: Bearer <token>。")

        user_id = str(headers.get("x-user-id") or "dev_user").strip() or "dev_user"
        role_id = str(headers.get("x-user-role") or "ADMIN").strip() or "ADMIN"
        return build_context_from_roles(self.store, user_id, [role_id])


def build_runtime_auth(role_store: SqliteRoleAuthStore) -> tuple[AuthProvider, Literal["dev", "jwt"]]:
    """Build production JWT, OIDC plugin, or dev header auth provider via entry_points."""
    raw_mode = os.environ.get("NOEMA_AUTH_MODE", "dev").strip().lower()
    auth_mode: Literal["dev", "jwt"] = "jwt" if raw_mode in ("jwt", "oidc") else "dev"
    plugin_name = os.environ.get("NOEMA_AUTH_PLUGIN", "").strip() or (
        "oidc" if raw_mode == "oidc" else ""
    )
    if plugin_name:
        plugins = discover_plugins("noema.auth_providers")
        if plugin_name not in plugins:
            raise RuntimeError(f"未找到已注册的 AuthProvider 插件: {plugin_name!r}")
        logger.info("已挂载外部 AuthProvider 插件: %s", plugin_name)
        return plugins[plugin_name](role_store), auth_mode

    secret = os.environ.get("NOEMA_JWT_SECRET", "").strip()
    if not secret:
        secret = secrets.token_hex(32)
        if auth_mode == "jwt":
            logger.warning("NOEMA_AUTH_MODE=jwt 但未设置 NOEMA_JWT_SECRET，已生成本进程临时密钥。")
    prev_raw = os.environ.get("NOEMA_JWT_PREVIOUS_SECRETS", "")
    prev_secrets = tuple(s.strip() for s in prev_raw.split(",") if s.strip())
    return (
        CompositeAuthProvider(
            role_store, auth_mode=auth_mode, jwt_secret=secret, fallback_secrets=prev_secrets
        ),
        auth_mode,
    )
