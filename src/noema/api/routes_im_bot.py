"""Bidirectional WeCom & Feishu @Noema chatbot webhook endpoints with RLS & audit."""

from __future__ import annotations

import hmac
import json
import os
import re
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from noema.adapters.storage.auth_store import DynamicRoleAuthProvider
from noema.api.runtime import RuntimeHolder
from noema.core.models import UserContext

_MENTION_RE = re.compile(r"^@(?:noema|格物问数|bot)\s*[:：]?\s*", re.IGNORECASE)


class WecomBotPayload(BaseModel):
    """Flexible WeCom callback payload accepting simplified or standard robot schema."""

    userid: str = ""
    text: str | dict[str, Any] = ""
    chat_id: str = "wecom_default"
    token: str = ""
    role_id: str | None = None


class FeishuBotPayload(BaseModel):
    """Feishu event callback supporting url_verification and message events."""

    type: str = ""
    challenge: str = ""
    token: str = ""
    userid: str = ""
    text: str = ""
    event: dict[str, Any] | None = None


def _verify_im_token(supplied: str) -> None:
    expected = os.environ.get("NOEMA_IM_BOT_TOKEN", "").strip()
    if expected and not hmac.compare_digest(supplied.strip(), expected):
        raise HTTPException(status_code=403, detail="IM 机器人回调 Token 校验失败。")


def _resolve_im_user(holder: RuntimeHolder, userid: str, requested_role: str | None = None) -> UserContext:
    raw_map = os.environ.get("NOEMA_IM_USER_ROLES", "").strip()
    role_map: dict[str, str] = {}
    if raw_map:
        try:
            parsed = json.loads(raw_map)
            if isinstance(parsed, dict):
                role_map = {str(k): str(v) for k, v in parsed.items()}
        except json.JSONDecodeError:
            role_map = {}

    if userid in role_map:
        role_id = role_map[userid]
    elif requested_role and os.environ.get("NOEMA_IM_BOT_TOKEN", "").strip():
        role_id = requested_role
    else:
        roles = {r.role_id for r in holder.role_store.list_roles()}
        role_id = "REGIONAL_ANALYST" if "REGIONAL_ANALYST" in roles else "GUEST_VIEWER"

    return DynamicRoleAuthProvider(holder.role_store).authenticate(
        {"x-user-id": f"im:{userid or 'anonymous'}", "x-user-role": role_id}
    )


def _format_markdown_reply(question: str, turn: Any) -> str:
    if turn.status == "clarify" and turn.clarification:
        opts = "\n".join(f"- {opt.label}" for opt in turn.clarification.options)
        return f"**[待澄清] {turn.clarification.question}**\n{opts}"
    if turn.source == "error" or turn.execution is None:
        return f"**问数异常**：{turn.summary}"

    cols = list(turn.execution.columns)
    rows = list(turn.execution.rows)[:6]
    lines = [f"**Noema · {question}**", "", turn.summary or "查询完成", ""]
    if cols and rows:
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| " + " | ".join(["---"] * len(cols)) + " |")
        for r in rows:
            vals = [str(r.get(c, "")) for c in cols]
            lines.append("| " + " | ".join(vals) + " |")
    lines.append(f"\n> 口径轨道：`{turn.source}` · 快照：`{turn.execution.snapshot_hash[:12]}`")
    return "\n".join(lines)


def _execute_im_turn(
    holder: RuntimeHolder,
    *,
    platform: str,
    userid: str,
    raw_text: str,
    requested_role: str | None = None,
) -> tuple[str, dict[str, Any]]:
    question = _MENTION_RE.sub("", raw_text.strip()).strip()
    if not question:
        return "请输入需要查询的业务问题，例如 `@Noema 各大区成交额`。", {"status": "empty"}
    user_ctx = _resolve_im_user(holder, userid, requested_role)
    started = time.perf_counter()
    turn = holder.orchestrator.handle_turn(
        session_id=f"im-{platform}-{userid or 'default'}",
        question=question,
        domain=holder.domain,
        user_context=user_ctx,
        adapter=holder.adapter,
    )
    duration_ms = int((time.perf_counter() - started) * 1000)
    holder.audit_store.record({
        "user_id": user_ctx.user_id,
        "roles": user_ctx.roles,
        "action": f"im_bot_{platform}",
        "dataset": turn.state.last_contract.dataset if turn.state.last_contract else "",
        "track": turn.source,
        "sql_text": turn.execution.compiled.sql if turn.execution else "",
        "row_policies": turn.execution.compiled.applied_row_policies if turn.execution else (),
        "row_count": turn.execution.row_count if turn.execution else 0,
        "status": turn.status,
        "duration_ms": duration_ms,
        "snapshot_hash": turn.execution.snapshot_hash if turn.execution else "",
    })
    return _format_markdown_reply(question, turn), {
        "status": turn.status,
        "source": turn.source,
        "roles": list(user_ctx.roles),
        "snapshot_hash": turn.execution.snapshot_hash if turn.execution else "",
    }


def build_im_bot_router(holder: RuntimeHolder) -> APIRouter:
    """Create APIRouter exposing WeCom & Feishu bidirectional @Noema callbacks."""
    router = APIRouter(prefix="/api/v1/im", tags=["im-bot"])

    @router.post("/wecom/callback")
    def wecom_callback(payload: WecomBotPayload) -> dict[str, Any]:
        _verify_im_token(payload.token)
        raw_text = (
            payload.text.get("content", "")
            if isinstance(payload.text, dict)
            else str(payload.text)
        )
        markdown, meta = _execute_im_turn(
            holder,
            platform="wecom",
            userid=payload.userid,
            raw_text=raw_text,
            requested_role=payload.role_id,
        )
        return {"msgtype": "markdown", "markdown": {"content": markdown}, "meta": meta}

    @router.post("/feishu/callback")
    def feishu_callback(payload: FeishuBotPayload) -> dict[str, Any]:
        if payload.type == "url_verification":
            return {"challenge": payload.challenge}
        _verify_im_token(payload.token)
        userid = payload.userid
        raw_text = payload.text
        if payload.event:
            sender = payload.event.get("sender") or {}
            sid = (sender.get("sender_id") or {}) if isinstance(sender, dict) else {}
            userid = str(sid.get("user_id") or sid.get("open_id") or userid)
            msg = payload.event.get("message") or {}
            if isinstance(msg, dict) and msg.get("content"):
                try:
                    raw_text = str(json.loads(str(msg["content"])).get("text") or raw_text)
                except json.JSONDecodeError:
                    raw_text = str(msg["content"])
        markdown, meta = _execute_im_turn(
            holder, platform="feishu", userid=userid, raw_text=raw_text
        )
        return {"msg_type": "text", "content": {"text": markdown}, "meta": meta}

    return router
