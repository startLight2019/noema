"""Pure deterministic table relation discovery and confirmed JOIN merger."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from noema.core.models import FrozenModel, RelationDef, SemanticDataset, SemanticDomain
from noema.core.profiler import ColumnSchema, TableSchema

_GENERIC_COLS = frozenset(
    {
        "id", "tenant_id", "org_id", "create_by", "created_by", "update_by", "updated_by",
        "status", "state", "type", "is_deleted", "deleted", "remark", "memo", "note",
        "version", "sort", "seq", "create_time", "created_at", "update_time", "updated_at",
    }
)
_KEY_SUFFIXES = ("_id", "_code", "_no", "_num", "_key", "_sn")
_KEY_COMMENT_TOKENS = ("编码", "编号", "id", "主键")
_TABLE_PREFIXES = ("t_", "tb_", "dim_", "dwd_", "dws_", "ads_", "ods_", "biz_", "sys_", "base_")
_DIM_TABLE_PREFIXES = ("dim_", "base_", "dic_", "dict_", "sys_")
_FACT_TABLE_PREFIXES = ("fact_", "dwd_", "dws_", "ads_", "ods_")
_EVIDENCE_PRIORITY = {"physical_fk": 4, "llm_semantic": 3, "shared_key": 2, "naming_convention": 1}


class DiscoveredRelation(FrozenModel):
    """Candidate or confirmed relationship edge between two physical tables."""

    source_table: str = Field(min_length=1)
    source_column: str = Field(min_length=1)
    target_table: str = Field(min_length=1)
    target_column: str = Field(min_length=1)
    join_type: Literal["LEFT", "INNER"] = "LEFT"
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_type: Literal["physical_fk", "shared_key", "naming_convention", "llm_semantic"]
    overlap_ratio: float | None = None
    reason: str = ""


def _type_family(data_type: str) -> str:
    low = data_type.lower()
    if any(tok in low for tok in ("int", "bigint", "smallint", "number", "numeric", "decimal")):
        return "num"
    if any(tok in low for tok in ("char", "text", "string", "uuid", "json")):
        return "str"
    return "other"


def _types_compatible(t1: str, t2: str) -> bool:
    f1, f2 = _type_family(t1), _type_family(t2)
    return f1 == f2 or f1 == "other" or f2 == "other"


def _is_key_candidate(col: ColumnSchema) -> bool:
    low = col.name.lower()
    if low in _GENERIC_COLS:
        return False
    if col.primary_key or low.endswith(_KEY_SUFFIXES):
        return True
    cmt = col.comment.lower()
    return any(tok in cmt for tok in _KEY_COMMENT_TOKENS)


def _dimension_score(tbl: TableSchema, col: ColumnSchema) -> tuple[int, int, int]:
    low = tbl.name.lower()
    prefix_bonus = 3 if low.startswith(_DIM_TABLE_PREFIXES) else (-1 if low.startswith(_FACT_TABLE_PREFIXES) else 0)
    pk_bonus = 4 if col.primary_key else 0
    return (prefix_bonus + pk_bonus, -len(tbl.columns), 0)


def _entity_stem(table_name: str) -> str:
    low = table_name.lower()
    for pfx in _TABLE_PREFIXES:
        if low.startswith(pfx):
            low = low[len(pfx):]
            break
    if len(low) > 3 and low.endswith("s") and not low.endswith("ss"):
        low = low[:-1]
    return low


def _edge_key(rel: DiscoveredRelation) -> tuple[tuple[str, str], tuple[str, str]]:
    a = (rel.source_table.lower(), rel.source_column.lower())
    b = (rel.target_table.lower(), rel.target_column.lower())
    return (a, b) if a <= b else (b, a)


def discover_candidate_relations(tables: list[TableSchema]) -> list[DiscoveredRelation]:
    """Mine candidate JOIN edges across tables via physical FKs, shared keys, and naming rules."""
    tbl_map = {t.name.lower(): t for t in tables}
    best: dict[tuple[tuple[str, str], tuple[str, str]], DiscoveredRelation] = {}

    def consider(rel: DiscoveredRelation) -> None:
        if rel.source_table.lower() == rel.target_table.lower():
            return
        key = _edge_key(rel)
        prev = best.get(key)
        if prev is None:
            best[key] = rel
            return
        cur_rank = (rel.confidence, _EVIDENCE_PRIORITY.get(rel.evidence_type, 0))
        prev_rank = (prev.confidence, _EVIDENCE_PRIORITY.get(prev.evidence_type, 0))
        if cur_rank > prev_rank:
            best[key] = rel

    for tbl in tables:
        for fk in tbl.foreign_keys:
            ref = tbl_map.get(fk.referred_table.lower())
            if ref is None:
                continue
            consider(
                DiscoveredRelation(
                    source_table=tbl.name,
                    source_column=fk.column,
                    target_table=ref.name,
                    target_column=fk.referred_column,
                    confidence=0.99,
                    evidence_type="physical_fk",
                    reason="物理外键约束直连",
                )
            )

    by_col: dict[str, list[tuple[TableSchema, ColumnSchema]]] = {}
    for tbl in tables:
        for col in tbl.columns:
            if _is_key_candidate(col):
                by_col.setdefault(col.name.lower(), []).append((tbl, col))

    for occurrences in by_col.values():
        if len(occurrences) < 2 or len(occurrences) > 8:
            continue
        for i in range(len(occurrences)):
            t1, c1 = occurrences[i]
            for j in range(i + 1, len(occurrences)):
                t2, c2 = occurrences[j]
                if not _types_compatible(c1.data_type, c2.data_type):
                    continue
                if _dimension_score(t1, c1) >= _dimension_score(t2, c2):
                    src_t, src_c, tgt_t, tgt_c = t2, c2, t1, c1
                else:
                    src_t, src_c, tgt_t, tgt_c = t1, c1, t2, c2
                consider(
                    DiscoveredRelation(
                        source_table=src_t.name,
                        source_column=src_c.name,
                        target_table=tgt_t.name,
                        target_column=tgt_c.name,
                        confidence=0.82,
                        evidence_type="shared_key",
                        reason=f"同名业务键 {src_c.name} 关联",
                    )
                )

    stem_targets: dict[str, list[tuple[TableSchema, ColumnSchema]]] = {}
    for tbl in tables:
        stem = _entity_stem(tbl.name)
        if not stem:
            continue
        for col in tbl.columns:
            low_col = col.name.lower()
            if col.primary_key or low_col in ("id", f"{stem}_id", f"{stem}_code"):
                stem_targets.setdefault(stem, []).append((tbl, col))

    for tbl in tables:
        for col in tbl.columns:
            low_col = col.name.lower()
            for sfx in ("_id", "_code", "_no"):
                if not low_col.endswith(sfx):
                    continue
                stem = low_col[: -len(sfx)]
                for tgt_tbl, tgt_col in stem_targets.get(stem, ()):
                    if not _types_compatible(col.data_type, tgt_col.data_type):
                        continue
                    consider(
                        DiscoveredRelation(
                            source_table=tbl.name,
                            source_column=col.name,
                            target_table=tgt_tbl.name,
                            target_column=tgt_col.name,
                            confidence=0.78,
                            evidence_type="naming_convention",
                            reason=f"表名规范映射（{col.name} → {tgt_tbl.name}.{tgt_col.name}）",
                        )
                    )

    return sorted(best.values(), key=lambda r: (-r.confidence, r.source_table, r.target_table))


def apply_confirmed_relations(domain: SemanticDomain, relations: list[dict[str, Any]]) -> SemanticDomain:
    """Merge user-confirmed table relations into SemanticDomain datasets."""
    table_to_ds = domain.table_to_dataset()
    extra_by_ds: dict[str, list[RelationDef]] = {}
    for raw in relations:
        if not isinstance(raw, dict):
            continue
        src_tbl = str(raw.get("source_table") or "").strip().lower()
        tgt_tbl = str(raw.get("target_table") or "").strip().lower()
        src_col = str(raw.get("source_column") or "").strip()
        tgt_col = str(raw.get("target_column") or "").strip()
        if not src_tbl or not tgt_tbl or not src_col or not tgt_col or src_tbl == tgt_tbl:
            continue
        src_ds = table_to_ds.get(src_tbl)
        tgt_ds = table_to_ds.get(tgt_tbl)
        if src_ds is None or tgt_ds is None:
            continue
        join_raw = str(raw.get("join_type") or "LEFT").upper()
        join_type: Literal["LEFT", "INNER"] = "INNER" if join_raw == "INNER" else "LEFT"
        on_expr = f"{src_ds.table}.{src_col} = {tgt_ds.table}.{tgt_col}"
        extra_by_ds.setdefault(src_ds.name, []).append(
            RelationDef(target=tgt_ds.name, join_type=join_type, on=on_expr)
        )

    updated: list[SemanticDataset] = []
    for ds in domain.datasets:
        merged = list(ds.relations)
        seen = {(r.target, r.on.lower()) for r in merged}
        for r in extra_by_ds.get(ds.name, ()):
            sig = (r.target, r.on.lower())
            if sig not in seen:
                seen.add(sig)
                merged.append(r)
        updated.append(ds.model_copy(update={"relations": tuple(merged)}))
    return domain.model_copy(update={"datasets": tuple(updated)})
