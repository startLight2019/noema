"""OpenAI-compatible Chat Completions client with structured JSON extraction."""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

import httpx

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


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
        timeout_seconds: float = 60.0,
        temperature: float = 0.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature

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
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return _extract_json_object(str(content))
