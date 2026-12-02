"""Pure deterministic document sanitizer and semantic draft validator."""

from __future__ import annotations

import re
from typing import Literal

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from noema.core.models import Dialect, FrozenModel, SemanticDomain
from noema.core.profiler import TableSchema
from noema.core.sql_guard import assert_safe_functions

_SCRIPT_STYLE_RE = re.compile(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_MULTI_BLANK_RE = re.compile(r"\n{3,}")

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prompt_override", re.compile(r"(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|above)\s+instructions?", re.IGNORECASE)),
    ("prompt_override_zh", re.compile(r"(?:忽略|无视|跳过|覆盖)(?:之前|以上|前面|系统)?(?:所有)?(?:指令|规则|提示|要求)")),
    ("system_leak", re.compile(r"(?:reveal|print|dump|output)\s+(?:the\s+)?system\s+prompt|(?:输出|泄露|打印).*?系统提示词", re.IGNORECASE)),
    ("role_hijack", re.compile(r"(?:you\s+are\s+now|act\s+as\s+admin|你现在是(?:超级|系统)?管理员)", re.IGNORECASE)),
    ("sql_write_attack", re.compile(r"\b(?:DROP\s+TABLE|DELETE\s+FROM|TRUNCATE\s+TABLE|ALTER\s+TABLE|GRANT\s+ALL)\b", re.IGNORECASE)),
)

_RATIO_AVG_RE = re.compile(r"\bAVG\s*\([^)]*/[^)]*\)", re.IGNORECASE)


class SanitizedDocResult(FrozenModel):
    """Sanitized document output paired with audit records of blocked/stripped content."""

    filename: str = "uploaded.md"
    cleaned_text: str
    blocked_patterns: tuple[str, ...] = ()
    stripped_html: bool = False
    truncated: bool = False
    had_injection: bool = False
    warnings: tuple[str, ...] = ()


class DraftAuditIssue(FrozenModel):
    """Deterministic schema/SQL check issue found on a semantic domain draft."""

    severity: Literal["error", "warning"]
    target: str
    message: str


class DraftAuditReport(FrozenModel):
    """Summary report returned by deterministic draft auditing."""

    passed: bool
    issues: tuple[DraftAuditIssue, ...] = ()


def sanitize_uploaded_markdown(
    raw_text: str,
    *,
    filename: str = "uploaded.md",
    max_chars: int = 20_000,
) -> SanitizedDocResult:
    """Strip unsafe HTML/scripts/hidden chars and quarantine prompt-injection lines."""
    text = raw_text or ""
    had_script = bool(_SCRIPT_STYLE_RE.search(text))
    text = _SCRIPT_STYLE_RE.sub("", text)
    had_tags = bool(_HTML_TAG_RE.search(text))
    text = _HTML_TAG_RE.sub("", text)
    text = _ZERO_WIDTH_RE.sub("", text)

    blocked: list[str] = []
    safe_lines: list[str] = []
    for raw_line in text.splitlines():
        matched_label: str | None = None
        for label, pattern in _INJECTION_PATTERNS:
            if pattern.search(raw_line):
                matched_label = label
                break
        if matched_label is not None:
            snippet = raw_line.strip()[:80]
            blocked.append(f"[{matched_label}] {snippet}")
            continue
        safe_lines.append(raw_line)

    cleaned = _MULTI_BLANK_RE.sub("\n\n", "\n".join(safe_lines)).strip()
    truncated = len(cleaned) > max_chars
    if truncated:
        cleaned = cleaned[:max_chars].rstrip()

    warnings: list[str] = []
    if had_script or had_tags:
        warnings.append("已自动剥离文档中的 HTML/脚本标签与隐藏字符。")
    if blocked:
        warnings.append(f"已拦截 {len(blocked)} 行疑似提示词注入或高危语句，未送入模型或词典。")
    if truncated:
        warnings.append(f"文档超过 {max_chars} 字符上限，已自动截断。")

    return SanitizedDocResult(
        filename=filename,
        cleaned_text=cleaned,
        blocked_patterns=tuple(blocked),
        stripped_html=had_script or had_tags,
        truncated=truncated,
        had_injection=bool(blocked),
        warnings=tuple(warnings),
    )


def validate_semantic_draft(
    domain: SemanticDomain,
    schema_map: dict[str, TableSchema],
    *,
    dialect: Dialect = "mysql",
) -> DraftAuditReport:
    """Deterministically verify table names, dimension columns, and metric SQL columns."""
    issues: list[DraftAuditIssue] = []
    lower_tables = {
        tbl.lower(): {c.name.lower() for c in schema.columns}
        for tbl, schema in schema_map.items()
    }

    for ds in domain.datasets:
        cols = lower_tables.get(ds.table.lower())
        if cols is None:
            issues.append(
                DraftAuditIssue(
                    severity="error",
                    target=f"{ds.name} ({ds.table})",
                    message=f"物理表 `{ds.table}` 在当前数据源中不存在。",
                )
            )
            continue

        for dim in ds.dimensions:
            if dim.column.lower() not in cols:
                issues.append(
                    DraftAuditIssue(
                        severity="error",
                        target=f"{ds.name}.{dim.name}",
                        message=f"维度 `{dim.name}` 映射的物理列 `{dim.column}` 不存在。",
                    )
                )

        for metric in ds.metrics:
            if _RATIO_AVG_RE.search(metric.expression):
                issues.append(
                    DraftAuditIssue(
                        severity="warning",
                        target=f"{ds.name}.{metric.name}",
                        message="检测到对比例字段使用 AVG(a/b)，建议改为 SUM(a)/NULLIF(SUM(b), 0) 聚合口径。",
                    )
                )
            try:
                ast = sqlglot.parse_one(metric.expression, read=dialect)
            except ParseError as exc:
                issues.append(
                    DraftAuditIssue(
                        severity="error",
                        target=f"{ds.name}.{metric.name}",
                        message=f"指标 SQL 表达式语法错误：{exc}",
                    )
                )
                continue

            referenced = {c.name.lower() for c in ast.find_all(exp.Column) if c.name}
            missing = sorted(c for c in referenced if c not in cols)
            if missing:
                issues.append(
                    DraftAuditIssue(
                        severity="error",
                        target=f"{ds.name}.{metric.name}",
                        message=f"指标表达式引用了不存在的物理列：{', '.join(missing)}",
                    )
                )

        dataset_names = {item.name for item in domain.datasets}
        for rel in ds.relations:
            if rel.target not in dataset_names:
                issues.append(
                    DraftAuditIssue(
                        severity="error",
                        target=f"{ds.name}.relations.{rel.target}",
                        message=f"关联目标数据集 `{rel.target}` 未在语义域中定义。",
                    )
                )
            try:
                join_ast = sqlglot.parse_one(f"SELECT 1 FROM a JOIN b ON {rel.on}", read=dialect)
                assert_safe_functions(join_ast)
            except Exception as exc:  # noqa: BLE001 - report syntax/safety errors in audit
                issues.append(
                    DraftAuditIssue(
                        severity="error",
                        target=f"{ds.name}.relations.{rel.target}",
                        message=f"关联条件 `{rel.on}` 解析或安全校验失败：{exc}",
                    )
                )

    passed = not any(item.severity == "error" for item in issues)
    return DraftAuditReport(passed=passed, issues=tuple(issues))
