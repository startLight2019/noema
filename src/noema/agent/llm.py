"""OpenAI-compatible Chat Completions client with structured JSON extraction."""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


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
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature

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

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Call /chat/completions and parse a JSON object payload."""
        url = (
            self.base_url
            if self.base_url.endswith("/chat/completions")
            else f"{self.base_url}/chat/completions"
        )
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        resp = self._post_completion(
            url, headers, system_prompt, user_prompt, use_json_format=True
        )
        if resp.status_code == 400:
            resp = self._post_completion(
                url, headers, system_prompt, user_prompt, use_json_format=False
            )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return _extract_json_object(str(content))
