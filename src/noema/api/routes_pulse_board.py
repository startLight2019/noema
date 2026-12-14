"""API routes for Bento live board cards and proactive Pulse metric monitoring."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from noema.adapters.interfaces import AuthProvider
from noema.adapters.net_guard import validate_outbound_url
from noema.adapters.notifications import WebhookChannel, WebhookNotifier
from noema.adapters.storage.board_store import PinnedCard
from noema.api.auth_deps import AuthDeps, make_auth_deps
from noema.api.runtime import RuntimeHolder
from noema.core.errors import ContractValidationError, PermissionDeniedError
from noema.core.executor import execute_governed_query
from noema.core.models import QueryContract
from noema.core.pulse import PulseRule, evaluate_pulse_rule


class PinCardRequest(BaseModel):
    """Payload to pin a governed QueryContract onto the Bento live board."""

    id: str | None = None
    title: str = Field(min_length=1)
    contract: QueryContract


class PulseRunRequest(BaseModel):
    """Payload to evaluate Pulse monitoring rules and optionally dispatch webhooks."""

    rule_ids: list[str] | None = None
    webhook_url: str = ""
    channel: WebhookChannel = "generic"


class PulseSchedulerConfigRequest(BaseModel):
    """Enable/disable periodic background Pulse inspection and interval."""

    enabled: bool = False
    interval_seconds: int = Field(default=300, ge=10, le=86400)
    webhook_url: str = ""
    channel: WebhookChannel = "generic"


def build_pulse_board_router(
    holder: RuntimeHolder, resolver: AuthProvider, auth: AuthDeps | None = None
) -> APIRouter:
    """Create APIRouter for Bento live board and proactive Pulse alerts."""
    active_auth = auth or make_auth_deps(holder, resolver)
    user_dep = [Depends(active_auth.require_non_embed_user)]
    admin_dep = [Depends(active_auth.require_admin)]
    router = APIRouter(prefix="/api/v1", tags=["pulse-board"])

    @router.get("/board/cards", dependencies=user_dep)
    def list_board_cards(
        request: Request,
        live: bool = Query(default=True),
    ) -> list[dict[str, Any]]:
        user_context = resolver.authenticate(request.headers)
        cards = holder.board_store.list_cards()
        ds_names = set(holder.domain.dataset_map().keys())
        output: list[dict[str, Any]] = []
        for card in cards:
            if card.contract.dataset not in ds_names:
                continue
            item: dict[str, Any] = card.model_dump(mode="json")
            if live:
                try:
                    res = execute_governed_query(
                        card.contract, holder.domain, user_context, holder.adapter
                    )
                    item["execution"] = res.model_dump(mode="json")
                except (PermissionDeniedError, ContractValidationError) as exc:
                    item["error"] = str(exc)
                except Exception as exc:  # noqa: BLE001 - isolate single card execution failure
                    item["error"] = f"实时查询失败：{exc}"
            output.append(item)
        return output

    @router.post("/board/cards", dependencies=user_dep)
    def pin_board_card(payload: PinCardRequest, request: Request) -> dict[str, Any]:
        user_context = resolver.authenticate(request.headers)
        try:
            execute_governed_query(payload.contract, holder.domain, user_context, holder.adapter)
        except PermissionDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ContractValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        card = PinnedCard(
            id=payload.id or f"card-{uuid.uuid4().hex[:8]}",
            title=payload.title,
            contract=payload.contract,
            created_at=datetime.now(UTC).isoformat(),
        )
        holder.board_store.save_card(card)
        return card.model_dump(mode="json")

    @router.delete("/board/cards/{card_id}", dependencies=user_dep)
    def remove_board_card(card_id: str) -> dict[str, Any]:
        if not holder.board_store.delete_card(card_id):
            raise HTTPException(status_code=404, detail=f"Card {card_id!r} not found.")
        return {"ok": True, "id": card_id}

    @router.get("/pulse/rules", dependencies=user_dep)
    def list_pulse_rules() -> list[dict[str, Any]]:
        ds_names = set(holder.domain.dataset_map().keys())
        return [
            r.model_dump(mode="json")
            for r in holder.board_store.list_rules()
            if r.dataset in ds_names
        ]

    @router.post("/pulse/rules", dependencies=admin_dep)
    def save_pulse_rule(rule: PulseRule) -> dict[str, Any]:
        saved = holder.board_store.save_rule(rule)
        return saved.model_dump(mode="json")

    @router.delete("/pulse/rules/{rule_id}", dependencies=admin_dep)
    def remove_pulse_rule(rule_id: str) -> dict[str, Any]:
        if not holder.board_store.delete_rule(rule_id):
            raise HTTPException(status_code=404, detail=f"Pulse rule {rule_id!r} not found.")
        return {"ok": True, "id": rule_id}

    @router.post("/pulse/run", dependencies=admin_dep)
    def run_pulse(
        request: Request, payload: PulseRunRequest | None = None
    ) -> dict[str, Any]:
        user_context = resolver.authenticate(request.headers)
        req = payload or PulseRunRequest()
        rules = holder.board_store.list_rules()
        if req.rule_ids:
            wanted = set(req.rule_ids)
            rules = [r for r in rules if r.id in wanted]
        else:
            ds_names = set(holder.domain.dataset_map().keys())
            rules = [r for r in rules if r.dataset in ds_names]

        alerts = []
        notified_count = 0
        webhook_url = req.webhook_url.strip()
        if webhook_url:
            try:
                webhook_url = validate_outbound_url(webhook_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        notifier = (
            WebhookNotifier(webhook_url, channel=req.channel) if webhook_url else None
        )
        for rule in rules:
            try:
                alert = evaluate_pulse_rule(rule, holder.domain, user_context, holder.adapter)
            except PermissionDeniedError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except ContractValidationError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            holder.board_store.save_alert(alert)
            alerts.append(alert.model_dump(mode="json"))
            if notifier is not None and alert.triggered:
                notifier.send(alert)
                notified_count += 1

        if holder.pulse_scheduler is not None:
            holder.pulse_scheduler.last_run_at = datetime.now(UTC).isoformat()

        return {"alerts": alerts, "notified_count": notified_count}

    @router.get("/pulse/alerts", dependencies=user_dep)
    def list_pulse_alerts(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, Any]]:
        ds_names = set(holder.domain.dataset_map().keys())
        if not ds_names:
            return []
        domain_rule_ids = {
            r.id for r in holder.board_store.list_rules() if r.dataset in ds_names
        }
        alerts = holder.board_store.list_alerts(limit=max(limit * 3, 100))
        filtered = [
            a
            for a in alerts
            if a.rule_id in domain_rule_ids
            or (a.why_report is not None and a.why_report.dataset in ds_names)
        ]
        return [a.model_dump(mode="json") for a in filtered[:limit]]

    @router.get("/pulse/scheduler", dependencies=user_dep)
    def get_pulse_scheduler() -> dict[str, Any]:
        return holder.pulse_scheduler.status() if holder.pulse_scheduler else {"enabled": False}

    @router.post("/pulse/scheduler", dependencies=admin_dep)
    def set_pulse_scheduler(payload: PulseSchedulerConfigRequest) -> dict[str, Any]:
        if holder.pulse_scheduler is None:
            raise HTTPException(status_code=503, detail="Pulse scheduler unavailable.")
        webhook_url = payload.webhook_url.strip()
        if webhook_url:
            try:
                webhook_url = validate_outbound_url(webhook_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return holder.pulse_scheduler.configure(
            enabled=payload.enabled,
            interval_seconds=payload.interval_seconds,
            webhook_url=webhook_url,
            channel=payload.channel,
        )

    return router
