"""Background periodic scheduler for proactive Pulse metric monitoring."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from noema.adapters.notifications import WebhookChannel, WebhookNotifier
from noema.core.models import UserContext
from noema.core.pulse import evaluate_pulse_rule

if TYPE_CHECKING:
    from noema.api.runtime import RuntimeHolder

logger = logging.getLogger("noema.pulse.scheduler")


class PulseScheduler:
    """Thread-based periodic Pulse evaluator writing history alerts and dispatching webhooks."""

    def __init__(self, holder: RuntimeHolder) -> None:
        self._holder = holder
        self._lock = threading.Lock()
        self._wakeup = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.enabled: bool = False
        self.interval_seconds: int = 300
        self.webhook_url: str = ""
        self.channel: WebhookChannel = "generic"
        self.last_run_at: str | None = None
        self.last_error: str | None = None

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "interval_seconds": self.interval_seconds,
                "channel": self.channel,
                "webhook_configured": bool(self.webhook_url.strip()),
                "last_run_at": self.last_run_at,
                "last_error": self.last_error,
            }

    def configure(
        self,
        *,
        enabled: bool,
        interval_seconds: int = 300,
        webhook_url: str = "",
        channel: WebhookChannel = "generic",
    ) -> dict[str, Any]:
        with self._lock:
            self.enabled = enabled
            self.interval_seconds = max(10, min(86400, int(interval_seconds)))
            self.webhook_url = webhook_url.strip()
            self.channel = channel
            if enabled and (self._thread is None or not self._thread.is_alive()):
                self._stop.clear()
                self._thread = threading.Thread(
                    target=self._run_loop, daemon=True, name="noema-pulse-scheduler"
                )
                self._thread.start()
        self._wakeup.set()
        return self.status()

    def stop(self) -> None:
        self._stop.set()
        self._wakeup.set()

    def run_once(self) -> list[dict[str, Any]]:
        holder = self._holder
        ds_names = set(holder.domain.dataset_map().keys())
        rules = [r for r in holder.board_store.list_rules() if r.dataset in ds_names]
        user_ctx = UserContext(user_id="pulse_scheduler", roles=("ADMIN",), allowed_datasets=None)
        notifier = (
            WebhookNotifier(self.webhook_url, channel=self.channel)
            if self.webhook_url.strip()
            else None
        )
        alerts: list[dict[str, Any]] = []
        for rule in rules:
            alert = evaluate_pulse_rule(rule, holder.domain, user_ctx, holder.adapter)
            holder.board_store.save_alert(alert)
            alerts.append(alert.model_dump(mode="json"))
            if notifier is not None and alert.triggered:
                notifier.send(alert)
        with self._lock:
            self.last_run_at = datetime.now(UTC).isoformat()
            self.last_error = None
        return alerts

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                enabled = self.enabled
                wait_secs = self.interval_seconds if enabled else 60
            if enabled:
                try:
                    self.run_once()
                except Exception as exc:  # noqa: BLE001 - keep scheduler loop alive
                    logger.warning("Pulse 定时巡检异常：%s", exc)
                    with self._lock:
                        self.last_error = str(exc)
            self._wakeup.wait(timeout=wait_secs)
            self._wakeup.clear()
