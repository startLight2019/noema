"""OpenAI-compatible Chat Completions client with transient retry and diagnostics."""

from __future__ import annotations

import ipaddress
import json
import re
import time
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any, Literal, Protocol
from urllib.parse import urlparse

import httpx

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_TRANSIENT_STATUS = frozenset({429, 502, 503, 504})


class LlmGatewayError(RuntimeError):
    """Structured error carrying HTTP/network failure metadata for UI diagnostics."""

    def __init__(
        self,
        message: str,
        *,
        category: Literal["network_error", "llm_http_error", "llm_parse_error"],
        model: str,
        endpoint: str,
        status_code: int | None = None,
        attempts: int = 1,
        raw_error: str = "",
        hint: str = "",
    ) -> None:
        super().__init__(message)
        self.category = category
        self.model = model
        self.endpoint = endpoint
        self.status_code = status_code
        self.attempts = attempts
        self.raw_error = raw_error or message
        self.hint = hint


def _should_trust_env(url: str) -> bool:
    """Bypass system HTTP proxies for localhost and RFC1918 private LAN addresses."""
    host = (urlparse(url).hostname or "").strip().lower()
    if not host or host == "localhost" or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local)
    except ValueError:
        return True


_RETRY_OBSERVER: ContextVar[Callable[[int, int, str], None] | None] = ContextVar(
    "noema_llm_retry_observer", default=None
)


def set_retry_observer(observer: Callable[[int, int, str], None] | None) -> None:
    """Register a per-context callback invoked before each transient LLM retry."""
    _RETRY_OBSERVER.set(observer)


def _notify_retry(attempt: int, total: int, reason: str) -> None:
    observer = _RETRY_OBSERVER.get()
    if observer is not None:
        observer(attempt, total, reason)


def _safe_endpoint_label(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


class LlmClient(Protocol):
    """Protocol implemented by LLM adapters and deterministic test stubs."""

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Return a parsed JSON object from a single system+user prompt."""


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("{") and text.endswith("}"):
        return dict(json.loads(text))
    match = _JSON_BLOCK_RE.search(text)
    if match:
        return dict(json.loads(match.group(1)))
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return dict(json.loads(text[start : end + 1]))
    raise ValueError("LLM response did not contain a valid JSON object.")


class OpenAICompatibleClient:
    """Minimal httpx client targeting standard /v1/chat/completions endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 90.0,
        temperature: float = 0.0,
        max_transport_retries: int = 2,
        retry_backoff_seconds: float = 0.5,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature
        self.max_transport_retries = max_transport_retries
        self.retry_backoff_seconds = retry_backoff_seconds

    def switch_model(self, model_name: str) -> None:
        """Switch active model identifier at runtime."""
        self.model = model_name

    def _post_completion(
        self,
        url: str,
        headers: dict[str, str],
        system_prompt: str,
        user_prompt: str,
        *,
        use_json_format: bool,
    ) -> httpx.Response:
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if use_json_format:
            payload["response_format"] = {"type": "json_object"}
        with httpx.Client(
            timeout=self.timeout_seconds,
            trust_env=_should_trust_env(url),
        ) as client:
            return client.post(url, headers=headers, json=payload)

    def _request_with_retry(
        self,
        url: str,
        headers: dict[str, str],
        system_prompt: str,
        user_prompt: str,
    ) -> httpx.Response:
        endpoint = _safe_endpoint_label(url)
        total_attempts = max(1, self.max_transport_retries + 1)
        last_exc: Exception | None = None
        last_resp: httpx.Response | None = None

        for attempt in range(1, total_attempts + 1):
            try:
                resp = self._post_completion(
                    url, headers, system_prompt, user_prompt, use_json_format=True
                )
                if resp.status_code == 400:
                    resp = self._post_completion(
                        url, headers, system_prompt, user_prompt, use_json_format=False
                    )
                if resp.status_code in _TRANSIENT_STATUS and attempt < total_attempts:
                    last_resp = resp
                    _notify_retry(attempt, total_attempts, f"网关返回 HTTP {resp.status_code}")
                    time.sleep(self.retry_backoff_seconds * attempt)
                    continue
                return resp
            except (httpx.TransportError, OSError) as exc:
                last_exc = exc
                if attempt < total_attempts:
                    _notify_retry(attempt, total_attempts, f"{type(exc).__name__}: {exc}")
                    time.sleep(self.retry_backoff_seconds * attempt)
                    continue
                raise LlmGatewayError(
                    f"模型网关连接失败（{endpoint}，模型 {self.model}）：{exc}",
                    category="network_error",
                    model=self.model,
                    endpoint=endpoint,
                    attempts=attempt,
                    raw_error=f"{type(exc).__name__}: {exc}",
                    hint=(
                        "网关连接被重置或超时（如 Errno 54 / ReadError）。"
                        "请检查网关连通性、内网代理设置、或切换顶栏模型后重试。"
                    ),
                ) from exc

        assert last_resp is not None or last_exc is not None
        assert last_resp is not None
        return last_resp

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Call /chat/completions and parse a JSON object payload."""
        url = (
            self.base_url
            if self.base_url.endswith("/chat/completions")
            else f"{self.base_url}/chat/completions"
        )
        endpoint = _safe_endpoint_label(url)
        headers = {"Content-Type": "application/json", "Connection": "close"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        resp = self._request_with_retry(url, headers, system_prompt, user_prompt)
        if resp.status_code >= 400:
            snippet = resp.text[:300].strip()
            raise LlmGatewayError(
                f"模型网关 HTTP {resp.status_code}（{endpoint}）：{snippet or resp.reason_phrase}",
                category="llm_http_error",
                model=self.model,
                endpoint=endpoint,
                status_code=resp.status_code,
                attempts=1,
                raw_error=f"HTTP {resp.status_code}: {snippet}",
                hint=(
                    "请检查 NOEMA_LLM_API_KEY、模型名称（如 DeepSeek-V4.1-Flash / GLM-5.3-Flash）"
                    "及网关配额限制。"
                ),
            )
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return _extract_json_object(str(content))
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmGatewayError(
                f"模型返回非预期结构或无效 JSON：{exc}",
                category="llm_parse_error",
                model=self.model,
                endpoint=endpoint,
                status_code=resp.status_code,
                attempts=1,
                raw_error=f"{type(exc).__name__}: {exc}",
                hint="模型输出未遵循 TurnProposal JSON 协议，可点击「重试提问」或切换模型。",
            ) from exc
