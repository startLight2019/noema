"""True-streaming progress events: ordering, liveness, retries, and self-correction."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from noema.agent.llm import LlmGatewayError
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.app import create_app
from noema.core.semantic import load_semantic_domain
from noema.server import SqliteDemoAdapter

ROOT = Path(__file__).resolve().parents[1]
DEMO_YAML = ROOT / "examples" / "demo" / "sales_domain.yaml"


class _SlowLlm:
    model = "SlowModel"

    def __init__(self, payloads: list[dict[str, Any]], delay: float = 0.4) -> None:
        self.payloads = list(payloads)
        self.delay = delay

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        time.sleep(self.delay)
        return self.payloads.pop(0)


def _client(tmp_path: Path, llm: Any) -> TestClient:
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=llm),
        domain=load_semantic_domain(DEMO_YAML),
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
    )
    return TestClient(app)


def _frames(client: TestClient, question: str) -> list[tuple[float, dict[str, Any]]]:
    out: list[tuple[float, dict[str, Any]]] = []
    began = time.perf_counter()
    with client.stream(
        "POST", "/api/v1/query/stream", json={"session_id": "s", "question": question}
    ) as resp:
        for line in resp.iter_lines():
            if line.startswith("data: "):
                out.append((time.perf_counter() - began, json.loads(line[6:])))
    return out


def _progress(frames: list[tuple[float, dict[str, Any]]]) -> list[tuple[float, dict[str, Any]]]:
    return [
        (t, f["payload"])
        for t, f in frames
        if f["type"] == "CUSTOM" and f["payload"].get("name") == "progress"
    ]


_QUERY = {
    "action": "query",
    "contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
    "explanation": "各大区成交额",
}


def test_progress_steps_stream_live_in_order(tmp_path: Path) -> None:
    frames = _frames(_client(tmp_path, _SlowLlm([_QUERY])), "随便问一个非认证问题")
    prog = _progress(frames)
    keys = [(p["step"], p["status"]) for _, p in prog]
    for expected in [
        ("retrieve_docs", "done"),
        ("retrieve", "done"),
        ("plan", "running"),
        ("plan", "done"),
        ("compile", "running"),
        ("compile", "done"),
        ("execute", "running"),
        ("execute", "done"),
        ("finalize", "done"),
    ]:
        assert expected in keys, expected
    assert keys.index(("plan", "running")) < keys.index(("plan", "done")) < keys.index(
        ("execute", "done")
    )
    # liveness: "plan running" must reach the client well before the model finishes (0.4s sleep)
    plan_running_at = next(t for t, p in prog if p["step"] == "plan" and p["status"] == "running")
    plan_done_at = next(t for t, p in prog if p["step"] == "plan" and p["status"] == "done")
    assert plan_done_at - plan_running_at >= 0.3
    types = [f["type"] for _, f in frames]
    assert types[-1] == "RUN_FINISHED"
    assert any(f["payload"].get("name") == "result_snapshot" for _, f in frames if f["type"] == "CUSTOM")


def test_self_correction_and_gateway_error_surface_in_timeline(tmp_path: Path) -> None:
    bad = {**_QUERY, "contract": {**_QUERY["contract"], "metrics": ["no_such_metric"]}}
    prog = _progress(_frames(_client(tmp_path, _SlowLlm([bad, _QUERY], 0.05)), "非认证问题甲"))
    steps = [(p["step"], p["status"]) for _, p in prog]
    assert ("compile", "error") in steps
    assert any(s.startswith("self_correct_") for s, _ in steps)
    assert steps.count(("plan", "running")) == 2

    class _Down:
        model = "DownModel"

        def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
            raise LlmGatewayError(
                "down", category="network_error", model="DownModel", endpoint="x",
                attempts=3, raw_error="ReadError", hint="检查网关",
            )

    frames = _frames(_client(tmp_path, _Down()), "非认证问题乙")
    assert ("plan", "error") in [(p["step"], p["status"]) for _, p in _progress(frames)]
    assert any(f["type"] == "RUN_ERROR" for _, f in frames)
