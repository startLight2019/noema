"""Embedded distribution routes: restricted JWT issuance, verification, and /embed.js."""

from __future__ import annotations

import html
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from noema.adapters.auth_jwt import (
    decode_hs256_jwt,
    encode_embed_jwt,
    extract_bearer_or_embed_token,
)
from noema.adapters.interfaces import AuthProvider
from noema.api.runtime import RuntimeHolder
from noema.core.errors import PermissionDeniedError

_EMBED_JS = """(function () {
  function buildUrl(base, opts) {
    var qs = new URLSearchParams();
    if (opts.token) qs.set("token", opts.token);
    if (opts.theme) qs.set("theme", opts.theme);
    if (opts.title) qs.set("title", opts.title);
    if (opts.question) qs.set("question", opts.question);
    return base.replace(/\\/+$/, "") + "/embed?" + qs.toString();
  }
  function createFrame(base, opts) {
    var iframe = document.createElement("iframe");
    iframe.src = buildUrl(base, opts);
    iframe.title = opts.title || "Noema 格物问数";
    iframe.style.width = opts.width || "100%";
    iframe.style.height = opts.height || "640px";
    iframe.style.border = "0";
    iframe.style.borderRadius = "12px";
    iframe.style.background = "transparent";
    iframe.setAttribute("allow", "clipboard-write");
    return iframe;
  }
  function mount(opts) {
    if (!opts || !opts.token) throw new Error("NoemaEmbed.mount requires token");
    var base = opts.baseUrl || "";
    var target = typeof opts.target === "string" ? document.querySelector(opts.target) : opts.target;
    if (!target) throw new Error("NoemaEmbed target container not found");
    target.innerHTML = "";
    var frame = createFrame(base, opts);
    target.appendChild(frame);
    return frame;
  }
  function openFloating(opts) {
    if (!opts || !opts.token) throw new Error("NoemaEmbed.openFloating requires token");
    var base = opts.baseUrl || "";
    var wrap = document.createElement("div");
    wrap.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:2147483000;display:flex;flex-direction:column;align-items:flex-end;gap:10px;";
    var panel = document.createElement("div");
    panel.style.cssText = "display:none;width:420px;max-width:calc(100vw - 32px);height:620px;max-height:calc(100vh - 100px);border-radius:14px;overflow:hidden;box-shadow:0 16px 48px rgba(0,0,0,0.22);background:#fff;";
    panel.appendChild(createFrame(base, Object.assign({}, opts, { width: "100%", height: "100%" })));
    var btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = opts.buttonLabel || "智能问数";
    btn.style.cssText = "border:0;border-radius:999px;padding:10px 18px;font-size:14px;font-weight:600;cursor:pointer;background:#1f6f5b;color:#fff;box-shadow:0 8px 24px rgba(0,0,0,0.18);";
    btn.onclick = function () { panel.style.display = panel.style.display === "none" ? "block" : "none"; };
    wrap.appendChild(panel);
    wrap.appendChild(btn);
    document.body.appendChild(wrap);
    return { panel: panel, button: btn };
  }
  window.NoemaEmbed = { mount: mount, openFloating: openFloating };
  var cs = document.currentScript;
  if (cs && cs.dataset && cs.dataset.token) {
    var base = new URL(cs.src, window.location.href).origin;
    var cfg = {
      baseUrl: base,
      token: cs.dataset.token,
      target: cs.dataset.target || "",
      theme: cs.dataset.theme || "light",
      title: cs.dataset.title || "",
      question: cs.dataset.question || "",
      width: cs.dataset.width || "100%",
      height: cs.dataset.height || "640px",
      buttonLabel: cs.dataset.buttonLabel || "智能问数"
    };
    if (cs.dataset.mode === "floating") openFloating(cfg);
    else if (cfg.target) mount(cfg);
  }
})();
"""


class EmbedTokenIssueRequest(BaseModel):
    """Issue a time-limited, scope-restricted embed JWT for iframe/JS snippets."""

    user_id: str = Field(default="embed_viewer", min_length=1, max_length=120)
    roles: list[str] = Field(default_factory=lambda: ["REGIONAL_ANALYST"], min_length=1)
    allowed_datasets: list[str] | None = None
    ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    allowed_origins: list[str] = Field(default_factory=list)
    theme: Literal["light", "dark"] = "light"
    title: str = Field(default="", max_length=80)
    workspace_id: str = Field(default="default", min_length=1, max_length=80)


def _decode_claims(resolver: AuthProvider, holder: RuntimeHolder, token: str) -> dict[str, Any]:
    decode_fn = getattr(resolver, "decode_token", None)
    if callable(decode_fn):
        return dict(decode_fn(token))
    if not holder.jwt_secret:
        raise PermissionDeniedError("服务端未配置签名密钥，无法校验嵌入令牌。")
    fallback = getattr(resolver, "fallback_secrets", ())
    return decode_hs256_jwt(token, holder.jwt_secret, fallback_secrets=fallback)


def build_embed_router(holder: RuntimeHolder, resolver: AuthProvider) -> APIRouter:
    """Create APIRouter for restricted embed JWT issuance, verification, and /embed.js."""
    router = APIRouter(tags=["embed"])

    @router.post("/api/v1/embed/tokens")
    def issue_embed_token(payload: EmbedTokenIssueRequest, request: Request) -> dict[str, Any]:
        caller = resolver.authenticate(request.headers)
        if "ADMIN" not in caller.roles:
            raise HTTPException(status_code=403, detail="仅 ADMIN 角色可签发嵌入分发令牌。")
        raw_token = extract_bearer_or_embed_token(request.headers)
        if raw_token:
            caller_claims = _decode_claims(resolver, holder, raw_token)
            if caller_claims.get("token_type") == "embed":
                raise HTTPException(status_code=403, detail="禁止使用嵌入令牌二次签发新令牌。")
        if not holder.jwt_secret:
            raise HTTPException(status_code=500, detail="服务端未配置 NOEMA_JWT_SECRET。")

        for role_id in payload.roles:
            if holder.role_store.get_role(role_id) is None:
                raise HTTPException(status_code=400, detail=f"未知角色：{role_id}")

        known_ds = set(holder.domain.dataset_map().keys())
        if payload.allowed_datasets is not None:
            unknown = [d for d in payload.allowed_datasets if d not in known_ds]
            if unknown:
                raise HTTPException(status_code=400, detail=f"未知数据集：{', '.join(unknown)}")

        token = encode_embed_jwt(
            payload.user_id,
            payload.roles,
            holder.jwt_secret,
            ttl_seconds=payload.ttl_seconds,
            allowed_datasets=payload.allowed_datasets,
            allowed_origins=payload.allowed_origins,
            workspace_id=payload.workspace_id,
        )
        expires_at = datetime.fromtimestamp(
            datetime.now(UTC).timestamp() + payload.ttl_seconds, tz=UTC
        ).isoformat()
        holder.audit_store.record({
            "user_id": caller.user_id,
            "roles": caller.roles,
            "action": "embed_token_issue",
            "dataset": ",".join(payload.allowed_datasets or ()) or "*",
            "status": "ok",
            "workspace_id": payload.workspace_id,
        })

        base = str(request.base_url).rstrip("/")
        params: dict[str, str] = {"token": token, "theme": payload.theme}
        if payload.title.strip():
            params["title"] = payload.title.strip()
        embed_url = f"{base}/embed?{urlencode(params)}"
        safe_url = html.escape(embed_url, quote=True)
        safe_title = html.escape(payload.title.strip() or "Noema 格物问数", quote=True)
        safe_tok = html.escape(token, quote=True)
        safe_script_src = html.escape(f"{base}/embed.js", quote=True)
        iframe_html = (
            f'<iframe src="{safe_url}" title="{safe_title}" '
            'width="100%" height="640" style="border:0;border-radius:12px;" '
            'allow="clipboard-write"></iframe>'
        )
        script_snippet = (
            '<div id="noema-embed"></div>\n'
            f'<script src="{safe_script_src}" data-token="{safe_tok}" '
            f'data-target="#noema-embed" data-theme="{html.escape(payload.theme, quote=True)}" '
            f'data-title="{safe_title}" data-height="640px"></script>'
        )
        return {
            "token": token,
            "expires_at": expires_at,
            "ttl_seconds": payload.ttl_seconds,
            "roles": list(payload.roles),
            "allowed_datasets": list(payload.allowed_datasets) if payload.allowed_datasets is not None else None,
            "embed_url": embed_url,
            "iframe_html": iframe_html,
            "script_snippet": script_snippet,
        }

    @router.get("/api/v1/embed/verify")
    def verify_embed_token(request: Request) -> dict[str, Any]:
        token = extract_bearer_or_embed_token(request.headers)
        if not token:
            raise HTTPException(status_code=401, detail="缺少嵌入访问令牌（Bearer 或 X-Embed-Token）。")
        claims = _decode_claims(resolver, holder, token)
        ctx = resolver.authenticate(request.headers)
        exp = claims.get("exp")
        expires_at = datetime.fromtimestamp(float(exp), tz=UTC).isoformat() if isinstance(exp, (int, float)) else None
        return {
            "valid": True,
            "token_type": str(claims.get("token_type") or "bearer"),
            "user_id": ctx.user_id,
            "roles": list(ctx.roles),
            "allowed_datasets": sorted(ctx.allowed_datasets) if ctx.allowed_datasets is not None else None,
            "allow_exploratory_sql": ctx.allow_exploratory_sql,
            "domain": holder.domain.domain,
            "expires_at": expires_at,
        }

    @router.get("/embed.js", include_in_schema=False)
    def serve_embed_js() -> Response:
        return Response(content=_EMBED_JS, media_type="application/javascript; charset=utf-8")

    return router
