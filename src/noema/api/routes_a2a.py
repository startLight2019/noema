"""Agent-to-Agent (A2A) Agent Card and JSON-RPC task execution routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from noema.adapters.interfaces import AuthProvider
from noema.api.runtime import RuntimeHolder


def _extract_user_text(message: dict[str, Any]) -> str:
    parts = message.get("parts") or []
    texts: list[str] = []
    for part in parts:
        if isinstance(part, dict) and part.get("type", "text") == "text":
            val = str(part.get("text") or "").strip()
            if val:
                texts.append(val)
    return "\n".join(texts).strip()


def build_a2a_router(holder: RuntimeHolder, resolver: AuthProvider) -> APIRouter:
    """Create APIRouter exposing A2A Agent Card and tasks/send JSON-RPC endpoint."""
    router = APIRouter(tags=["a2a"])

    @router.get("/.well-known/agent.json")
    def agent_card(request: Request) -> dict[str, Any]:
        base_url = str(request.base_url).rstrip("/")
        return {
            "name": "Noema",
            "description": "Contract-first, governed enterprise Data Agent (格物问数).",
            "version": "2.0.0",
            "url": f"{base_url}/a2a/tasks/send",
            "capabilities": {"streaming": True, "pushNotifications": False},
            "defaultInputModes": ["text/plain"],
            "defaultOutputModes": ["application/json", "text/plain"],
            "skills": [
                {
                    "id": "governed_query",
                    "name": "Governed Business Query",
                    "description": "Answer natural-language data questions with strict RLS and QueryContract.",
                },
                {
                    "id": "why_investigation",
                    "name": "Multi-Dimension Why Attribution",
                    "description": "Decompose metric deltas across dimensions with verified additive claims.",
                },
                {
                    "id": "glossary_search",
                    "name": "Business Glossary Retrieval",
                    "description": "Search governed metric definitions and business policy documents.",
                },
            ],
        }

    @router.post("/a2a/tasks/send")
    def handle_a2a_task(body: dict[str, Any], request: Request) -> dict[str, Any]:
        rpc_id = body.get("id")
        params = body.get("params") if isinstance(body.get("params"), dict) else body
        task_id = str(params.get("id") or "a2a-task")
        session_id = str(params.get("sessionId") or task_id)
        message = params.get("message") or {}
        question = _extract_user_text(message)
        if not question:
            raise HTTPException(status_code=400, detail="A2A message must contain a non-empty text part.")

        user_context = resolver.authenticate(request.headers)
        turn = holder.orchestrator.handle_turn(
            session_id=session_id,
            question=question,
            domain=holder.domain,
            user_context=user_context,
            adapter=holder.adapter,
        )

        if turn.status == "completed" and turn.execution is not None:
            a2a_state = "completed"
            artifacts = [
                {
                    "name": "query_result",
                    "parts": [
                        {"type": "text", "text": turn.summary},
                        {
                            "type": "data",
                            "data": {
                                "source": turn.source,
                                "sql": turn.execution.compiled.sql,
                                "snapshot_hash": turn.execution.snapshot_hash,
                                "columns": list(turn.execution.columns),
                                "rows": list(turn.execution.rows),
                            },
                        },
                    ],
                }
            ]
        elif turn.status == "clarify" and turn.clarification is not None:
            a2a_state = "input-required"
            artifacts = [
                {
                    "name": "clarification",
                    "parts": [{"type": "data", "data": turn.clarification.model_dump(mode="json")}],
                }
            ]
        else:
            a2a_state = "failed"
            artifacts = [{"name": "error", "parts": [{"type": "text", "text": turn.summary}]}]

        result = {
            "id": task_id,
            "sessionId": session_id,
            "status": {"state": a2a_state},
            "artifacts": artifacts,
        }
        if "jsonrpc" in body:
            return {"jsonrpc": "2.0", "id": rpc_id, "result": result}
        return result

    return router
