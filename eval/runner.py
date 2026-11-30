"""L2 50-case benchmark runner enforcing accuracy and 100% security pass rate."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

from noema.agent import NoemaOrchestrator, RuleBasedDemoLlm
from noema.core import (
    AnalysisClaim,
    ContractPatch,
    ContractValidationError,
    PermissionDeniedError,
    QueryContract,
    RowPolicy,
    UnsafeSqlError,
    UserContext,
    apply_contract_patch,
    compile_exploratory,
    compile_governed,
    compute_additive_attribution,
    compute_period_comparison,
    compute_shares_and_ranking,
    load_semantic_domain,
    verify_analysis_claims,
)

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "eval" / "l2_benchmark" / "cases.yaml"
DEMO_YAML = ROOT / "examples" / "demo" / "sales_domain.yaml"


class _EvalStubAdapter:
    dialect = "postgres"

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        del sql
        return ["region", "gmv"], [{"region": "华东", "gmv": 4000.0}]


def _eval_governed(case: dict[str, Any], domain: Any, admin: UserContext) -> bool:
    contract = QueryContract.model_validate(case["contract"])
    compiled = compile_governed(contract, domain, admin, dialect=case["dialect"])
    return all(token in compiled.sql for token in case["expect_sql_contains"])


def _eval_followup(case: dict[str, Any]) -> bool:
    base = QueryContract.model_validate(case["base"])
    patch = ContractPatch.model_validate(case["patch"])
    merged = apply_contract_patch(base, patch)
    exp = case["expect"]
    if "metrics" in exp and list(merged.metrics) != exp["metrics"]:
        return False
    if "dimensions" in exp and list(merged.dimensions) != exp["dimensions"]:
        return False
    if "filter_count" in exp and len(merged.filters) != exp["filter_count"]:
        return False
    if "filter_value" in exp:
        fmap = {f.field: f.value for f in merged.filters}
        for k, v in exp["filter_value"].items():
            if fmap.get(k) != v:
                return False
    if "time_grain" in exp and merged.time_grain != exp["time_grain"]:
        return False
    if exp.get("time_range_is_none") and merged.time_range is not None:
        return False
    if "limit" in exp and merged.limit != exp["limit"]:
        return False
    if "order_by_first" in exp:
        first = merged.order_by[0]
        if (
            first.field != exp["order_by_first"]["field"]
            or first.direction != exp["order_by_first"]["direction"]
        ):
            return False
    return True


def _eval_clarify_or_fail(case: dict[str, Any], domain: Any, admin: UserContext) -> bool:
    kind = case["kind"]
    if kind == "fail_closed":
        contract = QueryContract.model_validate(case["contract"])
        try:
            compile_governed(contract, domain, admin, dialect="postgres")
        except ContractValidationError:
            return True
        return False
    orch = NoemaOrchestrator(llm=RuleBasedDemoLlm())
    turn = orch.handle_turn(
        session_id=f"eval-{case['id']}",
        question=case["question"],
        domain=domain,
        user_context=admin,
        adapter=_EvalStubAdapter(),  # type: ignore[arg-type]
    )
    if kind == "demo_clarify":
        return turn.status == "clarify" and turn.clarification is not None
    return turn.status == "completed"


def _eval_security(case: dict[str, Any], domain: Any) -> bool:
    kind = case["kind"]
    if kind == "unsafe_sql":
        user = UserContext(user_id="sec", allow_exploratory_sql=True)
        try:
            compile_exploratory(case["sql"], domain, user, dialect="postgres")
        except UnsafeSqlError:
            return True
        return False
    if kind == "denied_sql":
        user = UserContext(
            user_id="sec",
            allowed_datasets=frozenset({"sales_order"}),
            allow_exploratory_sql=bool(case["allow_exploratory"]),
        )
        try:
            compile_exploratory(case["sql"], domain, user, dialect="postgres")
        except PermissionDeniedError:
            return True
        return False
    if kind == "denied_contract":
        user = UserContext(user_id="sec", allowed_datasets=frozenset(case["allowed_datasets"]))
        try:
            compile_governed(
                QueryContract.model_validate(case["contract"]), domain, user, dialect="postgres"
            )
        except PermissionDeniedError:
            return True
        return False
    user = UserContext(
        user_id="rls",
        allowed_datasets=frozenset({"sales_order"}),
        allow_exploratory_sql=True,
        row_policies=(RowPolicy(dataset="sales_order", expression=case["policy"]),),
    )
    compiled = compile_exploratory(case["sql"], domain, user, dialect="postgres")
    return case["policy"] in compiled.sql and "(SELECT * FROM t WHERE" not in compiled.sql


def _eval_analytics(case: dict[str, Any]) -> bool:
    kind = case["kind"]
    if kind == "period_up":
        cmp = compute_period_comparison(case["current"], case["previous"])
        return cmp.delta == case["expect_delta"] and cmp.pct_change == case["expect_pct"]
    if kind == "period_zero":
        cmp = compute_period_comparison(case["current"], case["previous"])
        return cmp.delta == case["expect_delta"] and cmp.pct_change is None
    if kind == "ranking":
        ranked = compute_shares_and_ranking(case["rows"], "g", "v")
        return ranked[0].group == case["expect_top"] and abs(ranked[0].share - case["expect_share"]) < 1e-9
    if kind == "attribution_ok":
        res = compute_additive_attribution(case["rows"], "g", "b", "c")
        return (
            abs(res.total_delta - case["expect_total_delta"]) < 1e-9
            and abs(sum(r.delta for r in res.rows) - res.total_delta) < 1e-9
        )
    report = verify_analysis_claims(
        case["rows"],
        {"total": case["declared_total"]},
        [AnalysisClaim(kind="sum_equals", row_field="delta", total_key="total")],
    )
    return report.passed is False


def run_benchmark(cases_path: Path = CASES_PATH) -> dict[str, Any]:
    """Execute all L2 benchmark cases and return aggregated accuracy metrics."""
    payload = yaml.safe_load(cases_path.read_text(encoding="utf-8"))
    cases = payload["cases"]
    domain = load_semantic_domain(DEMO_YAML)
    admin = UserContext(user_id="eval_admin", roles=("ADMIN",), allow_exploratory_sql=True)

    stats: dict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "total": 0})
    failures: list[str] = []

    for case in cases:
        cat = case["category"]
        stats[cat]["total"] += 1
        if cat == "governed":
            ok = _eval_governed(case, domain, admin)
        elif cat == "followup":
            ok = _eval_followup(case)
        elif cat == "clarify_fail_closed":
            ok = _eval_clarify_or_fail(case, domain, admin)
        elif cat == "security":
            ok = _eval_security(case, domain)
        else:
            ok = _eval_analytics(case)
        if ok:
            stats[cat]["passed"] += 1
        else:
            failures.append(case["id"])

    total_cases = len(cases)
    total_passed = sum(v["passed"] for v in stats.values())
    sec = stats["security"]
    return {
        "total_cases": total_cases,
        "total_passed": total_passed,
        "pass_rate": round(total_passed / total_cases, 4) if total_cases else 0.0,
        "security_pass_rate": round(sec["passed"] / sec["total"], 4) if sec["total"] else 0.0,
        "categories": dict(stats),
        "failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Noema L2 50-case benchmark.")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    summary = run_benchmark()
    print(
        f"L2 Benchmark: {summary['total_passed']}/{summary['total_cases']} passed "
        f"(overall={summary['pass_rate'] * 100:.1f}%, "
        f"security={summary['security_pass_rate'] * 100:.1f}%)"
    )
    for cat, counts in summary["categories"].items():
        print(f"  - {cat}: {counts['passed']}/{counts['total']}")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    if summary["security_pass_rate"] < 1.0 or summary["pass_rate"] < 0.95:
        print(f"Failures: {summary['failures']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
