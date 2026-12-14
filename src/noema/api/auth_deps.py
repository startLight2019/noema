"""Unified FastAPI authentication and authorization dependencies."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, Request

from noema.adapters.auth_jwt import (
    CompositeAuthProvider,
    decode_hs256_jwt,
    extract_bearer_or_embed_token,
)
from noema.adapters.interfaces import AuthProvider
from noema.api.runtime import RuntimeHolder
from noema.core.errors import PermissionDeniedError
from noema.core.models import UserContext


def _decode_token_claims(
    resolver: AuthProvider, holder: RuntimeHolder, token: str
) -> dict[str, Any] | None:
    decode_fn = getattr(resolver, "decode_token", None)
    if callable(decode_fn):
        try:
            return dict(decode_fn(token))
        except PermissionDeniedError:
            return None
    if not holder.jwt_secret:
        return None
    fallback = getattr(resolver, "fallback_secrets", ())
    try:
        return decode_hs256_jwt(token, holder.jwt_secret, fallback_secrets=fallback)
    except PermissionDeniedError:
        return None


@dataclass(frozen=True)
class AuthDeps:
    """FastAPI dependency callables bound to the active AuthProvider."""

    require_user: Callable[[Request], UserContext]
    require_non_embed_user: Callable[[Request], UserContext]
    require_admin: Callable[[Request], UserContext]


def make_auth_deps(holder: RuntimeHolder, resolver: AuthProvider | None = None) -> AuthDeps:
    """Construct unified authentication/authorization dependencies for API routers."""
    active_resolver = resolver or CompositeAuthProvider(
        holder.role_store, auth_mode=holder.auth_mode, jwt_secret=holder.jwt_secret
    )

    def require_user(request: Request) -> UserContext:
        cached = getattr(request.state, "user_context", None)
        if isinstance(cached, UserContext):
            return cached
        try:
            user_ctx = active_resolver.authenticate(request.headers)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        request.state.user_context = user_ctx
        return user_ctx

    def require_non_embed_user(request: Request) -> UserContext:
        user_ctx = require_user(request)
        raw_token = extract_bearer_or_embed_token(request.headers)
        if raw_token:
            claims = _decode_token_claims(active_resolver, holder, raw_token)
            if claims is not None and claims.get("token_type") == "embed":
                raise HTTPException(status_code=403, detail="嵌入令牌禁止访问管理或全量控制接口。")
        return user_ctx

    def require_admin(request: Request) -> UserContext:
        user_ctx = require_non_embed_user(request)
        if "ADMIN" not in user_ctx.roles:
            raise HTTPException(status_code=403, detail="需要 ADMIN 管理员权限。")
        return user_ctx

    return AuthDeps(
        require_user=require_user,
        require_non_embed_user=require_non_embed_user,
        require_admin=require_admin,
    )
