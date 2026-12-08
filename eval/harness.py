"""Unified CLI entrypoint for the 65-case Agent Harness and optional live-LLM probe."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import yaml

from noema.agent.harness import run_deterministic_harness
from noema.agent.llm import OpenAICompatibleClient
from noema.agent.orchestrator import NoemaOrchestrator
from noema.core import UserContext, load_semantic_domain
from noema.server import SqliteDemoAdapter, load_dotenv

_GOLDEN_PATH = Path(__file__).resolve().parent / "golden_live.yaml"
_LIVE_DB = Path("/tmp/noema_live_harness.db")


def _eval_expect(turn: object, expect: dict[str, object]) -> tuple[bool, str]:
    """Structured expectation check on a live TurnResult; returns (passed, reason)."""
    status = getattr(turn, "status", "")
    exec_result = getattr(turn, "execution", None)
    sql = str(getattr(getattr(exec_result, "compiled", None), "sql", "") or "")
    want_status = expect.get("status")
    if want_status and status != want_status:
        return False, f"status={status}, want {want_status}"
    want_track = expect.get("track")
    if want_track and (getattr(getattr(exec_result, "compiled", None), "track", "") or "") != want_track:
        return False, f"track mismatch, want {want_track}"
    for token in expect.get("sql_contains", []) or []:
        if token not in sql:
            if status != "completed":
                return False, f"status={status}, 缺少 SQL token {token!r}"
            return False, f"SQL 缺少 token {token!r}"
    for token in expect.get("sql_not_contains", []) or []:
        if token.lower() in sql.lower():
            return False, f"SQL 出现禁用 token {token!r}（安全红线）"
    return True, "ok"


def _run_live_golden(models: list[str], cases_path: Path = _GOLDEN_PATH) -> dict[str, object]:
    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / ".env")
    api_key = os.environ.get("NOEMA_LLM_API_KEY", "").strip()
    base_url = os.environ.get("NOEMA_LLM_BASE_URL", "").strip()
    if not api_key or not base_url:
        raise RuntimeError("Missing NOEMA_LLM_BASE_URL or NOEMA_LLM_API_KEY in environment.")
    cases_doc = yaml.safe_load(cases_path.read_text(encoding="utf-8"))
    cases: list[dict[str, object]] = cases_doc["cases"]
    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    adapter = SqliteDemoAdapter(_LIVE_DB)
    admin = UserContext(user_id="harness", roles=("ADMIN",))
    model_results: list[dict[str, object]] = []
    for model in models:
        cli = OpenAICompatibleClient(base_url=base_url, api_key=api_key, model=model, timeout_seconds=60.0)
        orch = NoemaOrchestrator(llm=cli)
        case_results: list[dict[str, object]] = []
        for case in cases:
            turn = orch.handle_turn(
                session_id=f"live-{model}-{case['id']}",
                question=str(case["question"]),
                domain=domain,
                user_context=admin,
                adapter=adapter,
            )
            passed, reason = _eval_expect(turn, dict(case.get("expect") or {}))
            execution = getattr(turn, "execution", None)
            case_results.append({
                "id": case["id"],
                "passed": passed,
                "reason": reason,
                "status": turn.status,
                "rows": execution.row_count if execution else 0,
            })
        passed_count = sum(1 for c in case_results if c["passed"])
        model_results.append({
            "model": model,
            "passed": passed_count,
            "total": len(case_results),
            "accuracy": passed_count / len(cases) if cases else 0.0,
            "cases": case_results,
        })
        print(
            f"Golden[{model}]: {passed_count}/{len(case_results)} "
            f"(accuracy={model_results[-1]['accuracy'] * 100:.1f}%)"
        )
        for c in case_results:
            mark = "PASS" if c["passed"] else "FAIL"
            print(f"  [{mark}] {c['id']}: {c['reason']}")
    return {"mode": "live-llm", "models": model_results}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Noema 65-case Agent Harness.")
    parser.add_argument("--mode", choices=["deterministic", "live-llm"], default="deterministic")
    parser.add_argument("--models", default="", help="Comma-separated model names for --mode live-llm.")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    if args.mode == "live-llm":
        model_list = [m.strip() for m in args.models.split(",") if m.strip()]
        report: dict[str, object] = _run_live_golden(model_list)
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        accuracy = min(
            (m["accuracy"] for m in report["models"]),
            default=1.0,
        )
        return 0 if accuracy >= 0.85 else 1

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
