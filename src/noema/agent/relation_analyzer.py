"""LLM-assisted full-database table relation inference with schema grounding and sample overlap checks."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

from pydantic import ValidationError

from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.llm import LlmClient, LlmGatewayError
from noema.core.profiler import TableSchema
from noema.core.relation_discovery import DiscoveredRelation, discover_candidate_relations

logger = logging.getLogger("noema.modeler")

_SYSTEM_PROMPT = """你是 Noema（格物问数）的企业数据架构与语义建模专家。
你会收到数据库精简表清单（每表一行：表名(注释): 关键列）以及规则层已挖掘的候选数量摘要。
确定性规则已自动保留有效候选边——**严禁把已有候选边全部重抄一遍！**

请严格返回极简**增量 JSON**（不要输出多余解释文本）：
{
  "summary": "<一句话简体中文总结：概括该库由哪些核心实体/事实表与维表组成、核心关联骨架>",
  "rejected": ["<可选，仅列出确属字段名巧合的误匹配，格式 tableA.colA->tableB.colB>"],
  "extra_relations": [
    {
      "source_table": "<事实表/子表精确表名>",
      "source_column": "<源列精确列名>",
      "target_table": "<维表/主表精确表名>",
      "target_column": "<目标列精确列名>",
      "join_type": "LEFT",
      "confidence": 0.88,
      "reason": "<简洁中文解释关联原因>"
    }
  ]
}

要求：
1. `extra_relations` 只补充未覆盖的隐式跨命名关联（最多 8 条，例如 goods_code ↔ sku_no、model_id ↔ models.id）。
2. 严禁捏造表清单中不存在的表名或列名。"""


def _compact_schema_for_llm(tables: list[TableSchema]) -> list[str]:
    lines: list[str] = []
    for tbl in tables:
        key_cols = [
            c.name
            for c in tbl.columns
            if c.primary_key or c.name.lower().endswith(("_id", "_code", "_no", "_num", "_key", "_sn"))
        ][:8]
        if not key_cols:
            key_cols = [c.name for c in tbl.columns[:6]]
        else:
            extra_names = [c.name for c in tbl.columns if c.name not in key_cols][:3]
            key_cols = [*key_cols, *extra_names]
        prefix = f"{tbl.name}({tbl.comment})" if tbl.comment else tbl.name
        lines.append(f"{prefix}: {', '.join(key_cols)}")
    return lines


def _rejected_pairs(raw_rejected: Any) -> set[tuple[tuple[str, str], tuple[str, str]]]:
    pairs: set[tuple[tuple[str, str], tuple[str, str]]] = set()
    if not isinstance(raw_rejected, list):
        return pairs
    for item in raw_rejected:
        if isinstance(item, dict):
            st = str(item.get("source_table") or "").strip().lower()
            sc = str(item.get("source_column") or "").strip().lower()
            tt = str(item.get("target_table") or "").strip().lower()
            tc = str(item.get("target_column") or "").strip().lower()
        elif isinstance(item, str) and "->" in item:
            left, right = item.split("->", 1)
            if "." not in left or "." not in right:
                continue
            st, sc = (p.strip().lower() for p in left.split(".", 1))
            tt, tc = (p.strip().lower() for p in right.split(".", 1))
        else:
            continue
        if st and sc and tt and tc:
            a, b = (st, sc), (tt, tc)
            pairs.add((a, b) if a <= b else (b, a))
    return pairs


def _merge_incremental_relations(
    raw: dict[str, Any],
    tables: list[TableSchema],
    heuristic: list[DiscoveredRelation],
) -> list[DiscoveredRelation]:
    tbl_by_low = {t.name.lower(): t for t in tables}
    col_by_low = {t.name.lower(): {c.name.lower(): c.name for c in t.columns} for t in tables}
    rejected = _rejected_pairs(raw.get("rejected"))

    merged: list[DiscoveredRelation] = []
    seen_pairs: set[tuple[tuple[str, str], tuple[str, str]]] = set()
    for cand in heuristic:
        pair = _undirected_pair(cand)
        if cand.evidence_type != "physical_fk" and pair in rejected:
            continue
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            merged.append(cand)

    raw_extras = raw["extra_relations"] if "extra_relations" in raw else raw.get("relations")
    if isinstance(raw_extras, list):
        for item in raw_extras[:15]:
            if not isinstance(item, dict):
                continue
            st_raw = str(item.get("source_table") or "").strip().lower()
            tt_raw = str(item.get("target_table") or "").strip().lower()
            sc_raw = str(item.get("source_column") or "").strip().lower()
            tc_raw = str(item.get("target_column") or "").strip().lower()
            if not st_raw or not tt_raw or st_raw == tt_raw:
                continue
            src_tbl = tbl_by_low.get(st_raw)
            tgt_tbl = tbl_by_low.get(tt_raw)
            if src_tbl is None or tgt_tbl is None:
                logger.debug("丢弃 LLM 幻觉表关联: %s -> %s", st_raw, tt_raw)
                continue
            src_col = col_by_low[st_raw].get(sc_raw)
            tgt_col = col_by_low[tt_raw].get(tc_raw)
            if src_col is None or tgt_col is None:
                logger.debug("丢弃 LLM 幻觉列关联: %s.%s -> %s.%s", src_tbl.name, sc_raw, tgt_tbl.name, tc_raw)
                continue
            try:
                conf = float(item.get("confidence", 0.85))
            except (TypeError, ValueError):
                conf = 0.85
            conf = max(0.0, min(1.0, conf))
            join_raw = str(item.get("join_type") or "LEFT").upper()
            join_type: Literal["LEFT", "INNER"] = "INNER" if join_raw == "INNER" else "LEFT"
            rel = DiscoveredRelation(
                source_table=src_tbl.name,
                source_column=src_col,
                target_table=tgt_tbl.name,
                target_column=tgt_col,
                join_type=join_type,
                confidence=round(conf, 2),
                evidence_type="llm_semantic",
                reason=str(item.get("reason") or "AI 语义关联推理").strip(),
            )
            pair = _undirected_pair(rel)
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                merged.append(rel)

    return sorted(merged, key=lambda r: (-r.confidence, r.source_table, r.target_table))


def _undirected_pair(rel: DiscoveredRelation) -> tuple[tuple[str, str], tuple[str, str]]:
    a = (rel.source_table.lower(), rel.source_column.lower())
    b = (rel.target_table.lower(), rel.target_column.lower())
    return (a, b) if a <= b else (b, a)


def _attach_sample_overlaps(
    relations: list[DiscoveredRelation],
    adapter: Any,
) -> list[DiscoveredRelation]:
    sample_fn = getattr(adapter, "sample_column_values", None)
    if not callable(sample_fn):
        return relations
    cache: dict[tuple[str, str], set[str]] = {}

    def fetch_samples(tbl: str, col: str) -> set[str]:
        key = (tbl, col)
        if key not in cache:
            try:
                vals = sample_fn(tbl, col, limit=30)
                cache[key] = {str(v).strip() for v in vals if v is not None and str(v).strip()}
            except Exception as exc:  # noqa: BLE001 - sample probe is best-effort
                logger.debug("样本关联验证跳过 %s.%s: %s", tbl, col, exc)
                cache[key] = set()
        return cache[key]

    enriched: list[DiscoveredRelation] = []
    for idx, rel in enumerate(relations):
        if idx >= 8:
            enriched.append(rel)
            continue
        s1 = fetch_samples(rel.source_table, rel.source_column)
        s2 = fetch_samples(rel.target_table, rel.target_column)
        if s1 and s2:
            ratio = round(len(s1 & s2) / len(s1), 3)
            enriched.append(rel.model_copy(update={"overlap_ratio": ratio}))
        else:
            enriched.append(rel)
    return enriched


def analyze_table_relations(
    *,
    llm: LlmClient | None,
    tables: list[TableSchema],
    adapter: Any = None,
    verify_overlap: bool = True,
) -> dict[str, Any]:
    """Analyze intra-database table JOIN relationships using heuristics + incremental LLM patch + sample overlap."""
    started = time.perf_counter()
    heuristic = discover_candidate_relations(tables)
    relations = heuristic
    used_llm = False
    summary = (
        f"共扫描 {len(tables)} 张表，通过外键与命名规则发现 {len(heuristic)} 条潜在关联。"
        if heuristic
        else f"共扫描 {len(tables)} 张表，暂未检测到明显的跨表关联键。"
    )

    if llm is not None and not isinstance(llm, RuleBasedDemoLlm) and len(tables) >= 2:
        sample_edges = ", ".join(
            f"{r.source_table}.{r.source_column}->{r.target_table}.{r.target_column}"
            for r in heuristic[:12]
        )
        user_prompt = (
            "表清单:\n"
            + "\n".join(_compact_schema_for_llm(tables))
            + f"\n已有确定性候选 {len(heuristic)} 条"
            + (f"（示例：{sample_edges}）" if sample_edges else "")
        )
        try:
            raw = llm.complete_json(_SYSTEM_PROMPT, user_prompt)
            relations = _merge_incremental_relations(raw, tables, heuristic)
            used_llm = True
            raw_summary = str(raw.get("summary") or "").strip()
            if raw_summary:
                summary = raw_summary
        except (LlmGatewayError, ValidationError, ValueError, RuntimeError, OSError) as exc:
            logger.warning("LLM 表关联分析失败，已回退至确定性规则候选：%s", exc)

    if verify_overlap and adapter is not None and relations:
        relations = _attach_sample_overlaps(relations, adapter)

    duration_ms = int((time.perf_counter() - started) * 1000)
    return {
        "analyzed_table_count": len(tables),
        "used_llm": used_llm,
        "duration_ms": duration_ms,
        "summary": summary,
        "relations": [r.model_dump(mode="json") for r in relations],
    }
