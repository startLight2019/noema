"""API routes for Bento live board cards and proactive Pulse metric monitoring."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from noema.adapters.interfaces import AuthProvider
from noema.adapters.notifications import WebhookChannel, WebhookNotifier
from noema.adapters.storage.board_store import PinnedCard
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


def build_pulse_board_router(holder: RuntimeHolder, resolver: AuthProvider) -> APIRouter:
    """Create APIRouter for Bento live board and proactive Pulse alerts."""
    router = APIRouter(prefix="/api/v1", tags=["pulse-board"])

    @router.get("/board/cards")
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
            output.append(item)
        return output

    @router.post("/board/cards")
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

    @router.delete("/board/cards/{card_id}")
    def remove_board_card(card_id: str) -> dict[str, Any]:
        if not holder.board_store.delete_card(card_id):
            raise HTTPException(status_code=404, detail=f"Card {card_id!r} not found.")
        return {"ok": True, "id": card_id}

    @router.get("/pulse/rules")
    def list_pulse_rules() -> list[dict[str, Any]]:
        ds_names = set(holder.domain.dataset_map().keys())
        return [
            r.model_dump(mode="json")
            for r in holder.board_store.list_rules()
            if r.dataset in ds_names
        ]

    @router.post("/pulse/rules")
    def save_pulse_rule(rule: PulseRule) -> dict[str, Any]:
        saved = holder.board_store.save_rule(rule)
        return saved.model_dump(mode="json")

    @router.delete("/pulse/rules/{rule_id}")
    def remove_pulse_rule(rule_id: str) -> dict[str, Any]:
        if not holder.board_store.delete_rule(rule_id):
            raise HTTPException(status_code=404, detail=f"Pulse rule {rule_id!r} not found.")
        return {"ok": True, "id": rule_id}

    @router.post("/pulse/run")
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
        notifier = (
            WebhookNotifier(req.webhook_url, channel=req.channel)
            if req.webhook_url.strip()
            else None
        )
        for rule in rules:
            try:
                alert = evaluate_pulse_rule(rule, holder.domain, user_context, holder.adapter)
            except PermissionDeniedError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except ContractValidationError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            alerts.append(alert.model_dump(mode="json"))
            if notifier is not None and alert.triggered:
                notifier.send(alert)
                notified_count += 1

        return {"alerts": alerts, "notified_count": notified_count}

    return router
