"""Webhook notification adapter for WeCom, Feishu, and generic HTTP endpoints."""

from __future__ import annotations

from typing import Any, Literal

import httpx

from noema.adapters.net_guard import validate_outbound_url
from noema.agent.llm import _should_trust_env
from noema.core.pulse import PulseAlert

WebhookChannel = Literal["generic", "wecom", "feishu"]


class WebhookNotifier:
    """Delivers PulseAlert briefs to WeCom, Feishu, or generic webhook targets."""

    def __init__(
        self,
        webhook_url: str,
        *,
        channel: WebhookChannel = "generic",
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.webhook_url = webhook_url.strip()
        self.channel: WebhookChannel = channel
        self.timeout = timeout
        self.transport = transport

    def build_payload(self, alert: PulseAlert) -> dict[str, Any]:
        """Format a PulseAlert for the selected messaging platform."""
        if self.channel == "wecom":
            return {"msgtype": "markdown", "markdown": {"content": alert.markdown_brief}}
        if self.channel == "feishu":
            return {"msg_type": "text", "content": {"text": alert.markdown_brief}}
        return alert.model_dump(mode="json")

    def send(self, alert: PulseAlert) -> dict[str, Any]:
        """POST formatted alert payload to the configured webhook endpoint."""
        target_url = validate_outbound_url(self.webhook_url)
        payload = self.build_payload(alert)
        with httpx.Client(
            timeout=self.timeout,
            trust_env=_should_trust_env(target_url),
            transport=self.transport,
        ) as client:
            resp = client.post(target_url, json=payload)
            resp.raise_for_status()
            return {"ok": True, "status_code": resp.status_code, "channel": self.channel}
