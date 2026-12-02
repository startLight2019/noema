"""Unified CLI entrypoint for the 65-case Agent Harness and optional live-LLM probe."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from noema.agent.harness import run_deterministic_harness
from noema.agent.llm import OpenAICompatibleClient
from noema.agent.orchestrator import NoemaOrchestrator
from noema.core import UserContext, load_semantic_domain
from noema.server import SqliteDemoAdapter, load_dotenv


def _probe_live_models(models: list[str]) -> list[dict[str, object]]:
    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / ".env")
    api_key = os.environ.get("NOEMA_LLM_API_KEY", "").strip()
    base_url = os.environ.get("NOEMA_LLM_BASE_URL", "").strip()
    if not api_key or not base_url:
        raise RuntimeError("Missing NOEMA_LLM_BASE_URL or NOEMA_LLM_API_KEY in environment.")
    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    adapter = SqliteDemoAdapter(Path("/tmp/noema_live_harness.db"))
    admin = UserContext(user_id="harness", roles=("ADMIN",))
    results: list[dict[str, object]] = []
    for model in models:
        cli = OpenAICompatibleClient(base_url=base_url, api_key=api_key, model=model, timeout_seconds=30.0)
        orch = NoemaOrchestrator(llm=cli)
        turn = orch.handle_turn(session_id=f"live-{model}", question="各大区成交额按降序排名前3", domain=domain, user_context=admin, adapter=adapter)
        results.append({"model": model, "status": turn.status, "rows": turn.execution.row_count if turn.execution else 0})
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Noema 65-case Agent Harness.")
    parser.add_argument("--mode", choices=["deterministic", "live-llm"], default="deterministic")
    parser.add_argument("--models", default="", help="Comma-separated model names for --mode live-llm.")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    if args.mode == "live-llm":
        model_list = [m.strip() for m in args.models.split(",") if m.strip()]
        report: dict[str, object] = {"mode": "live-llm", "results": _probe_live_models(model_list)}
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    summary = run_deterministic_harness()
    print(
        f"Agent Harness: {summary['total_passed']}/{summary['total_cases']} passed "
        f"(overall={summary['pass_rate'] * 100:.1f}%, "
        f"security={summary['security_pass_rate'] * 100:.1f}%, "
        f"duration={summary['duration_ms']}ms)"
    )
    for cat, counts in summary["categories"].items():
        print(f"  - {cat}: {counts['passed']}/{counts['total']}")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if summary["security_pass_rate"] == 1.0 and not summary["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
