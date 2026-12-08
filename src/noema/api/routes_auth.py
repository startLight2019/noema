"""Authentication helper routes: JWT refresh with key-rotation migration and caller info."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from noema.adapters.auth_jwt import refresh_access_jwt
from noema.adapters.interfaces import AuthProvider
from noema.api.runtime import RuntimeHolder


class RefreshTokenRequest(BaseModel):
    """Payload exchanging a valid refresh JWT for a fresh access token."""

    refresh_token: str = Field(min_length=1)


def build_auth_router(holder: RuntimeHolder, resolver: AuthProvider) -> APIRouter:
    """Create APIRouter for /api/v1/auth/refresh and /api/v1/auth/me."""
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

    @router.post("/refresh")
    def refresh_token(payload: RefreshTokenRequest) -> dict[str, Any]:
        fallback = tuple(getattr(resolver, "fallback_secrets", ()) or ())
        token, exp_ts = refresh_access_jwt(
            payload.refresh_token,
            holder.jwt_secret,
            fallback_secrets=fallback,
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_at": datetime.fromtimestamp(exp_ts, tz=UTC).isoformat(),
        }

    @router.get("/me")
    def current_caller(request: Request) -> dict[str, Any]:
        ctx = resolver.authenticate(request.headers)
        return {
            "user_id": ctx.user_id,
            "roles": list(ctx.roles),
            "allowed_datasets": sorted(ctx.allowed_datasets) if ctx.allowed_datasets is not None else None,
            "allow_exploratory_sql": ctx.allow_exploratory_sql,
            "auth_mode": holder.auth_mode,
        }

    return router
