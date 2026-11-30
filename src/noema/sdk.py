"""Official Python SDK for interacting with a Noema server."""

from __future__ import annotations

import json
from typing import Any

import httpx

from noema.agent.llm import _should_trust_env
from noema.core.models import QueryContract
from noema.core.why_engine import WhyInvestigationRequest


class NoemaClient:
    """Synchronous Python SDK wrapping Noema REST, AG-UI SSE, Why, and glossary APIs."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8090",
        *,
        api_token: str = "",
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.timeout = timeout
        self.transport = transport

    def _client(self) -> httpx.Client:
        headers = {"Content-Type": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=self.timeout,
            trust_env=_should_trust_env(self.base_url),
            transport=self.transport,
        )

    def health(self) -> dict[str, Any]:
        with self._client() as client:
            resp = client.get("/health")
            resp.raise_for_status()
            return dict(resp.json())

    def list_metrics(self) -> dict[str, Any]:
        with self._client() as client:
            resp = client.get("/api/v1/domain/metrics")
            resp.raise_for_status()
            return dict(resp.json())

    def ask(self, question: str, *, session_id: str = "sdk") -> dict[str, Any]:
        """Execute a natural-language question via AG-UI SSE and return final turn result."""
        with self._client() as client:
            resp = client.post(
                "/api/v1/query/stream",
                json={"session_id": session_id, "question": question},
            )
            resp.raise_for_status()
            events: list[dict[str, Any]] = []
            snapshot: dict[str, Any] = {}
            clarification: dict[str, Any] | None = None
            error_msg = ""

            for frame in resp.text.split("\n\n"):
                data_line = next(
                    (line for line in frame.splitlines() if line.startswith("data: ")),
                    None,
                )
                if not data_line:
                    continue
                parsed = json.loads(data_line[6:])
                events.append(parsed)
                etype = parsed.get("type")
                payload = parsed.get("payload") or {}
                if etype == "CUSTOM" and payload.get("name") == "result_snapshot":
                    snapshot = payload
                elif etype == "CUSTOM" and payload.get("name") == "clarification":
                    clarification = payload
                elif etype == "RUN_ERROR":
                    error_msg = str(payload.get("error") or "Execution error")

            return {
                "ok": not error_msg,
                "error": error_msg,
                "clarification": clarification,
                "snapshot": snapshot,
                "events": events,
            }

    def query_contract(self, contract: QueryContract | dict[str, Any]) -> dict[str, Any]:
        """Execute a QueryContract directly without calling an LLM."""
        body = (
            contract.model_dump(mode="json")
            if isinstance(contract, QueryContract)
            else dict(contract)
        )
        with self._client() as client:
            resp = client.post("/api/v1/query/contract", json=body)
            resp.raise_for_status()
            return dict(resp.json())

    def investigate_why(
        self, request: WhyInvestigationRequest | dict[str, Any]
    ) -> dict[str, Any]:
        """Run a multi-dimension Why root-cause investigation with verified claims."""
        body = (
            request.model_dump(mode="json")
            if isinstance(request, WhyInvestigationRequest)
            else dict(request)
        )
        with self._client() as client:
            resp = client.post("/api/v1/analysis/why", json=body)
            resp.raise_for_status()
            return dict(resp.json())

    def search_docs(self, query: str, *, top_k: int = 3) -> list[dict[str, Any]]:
        """Search mounted Markdown business glossary and policy docs."""
        with self._client() as client:
            resp = client.get("/api/v1/docs/search", params={"q": query, "top_k": top_k})
            resp.raise_for_status()
            return list(resp.json())

    def switch_model(self, model_name: str) -> dict[str, Any]:
        """Switch active LLM model on the connected Noema server."""
        with self._client() as client:
            resp = client.post("/api/v1/models/active", json={"model": model_name})
            resp.raise_for_status()
            return dict(resp.json())
