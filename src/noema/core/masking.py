"""Post-query column masking and deterministic SHA-256 snapshot fingerprinting."""

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

from noema.core.models import ColumnMask


def _mask_phone(value: Any) -> Any:
    if value is None:
        return None
    text = str(value)
    if len(text) <= 7:
        return "*" * len(text)
    return f"{text[:3]}****{text[-4:]}"


def _mask_id(value: Any) -> Any:
    if value is None:
        return None
    text = str(value)
    if len(text) <= 6:
        return "*" * len(text)
    return f"{text[:3]}{'*' * (len(text) - 6)}{text[-3:]}"


def _hash_value(value: Any) -> Any:
    if value is None:
        return None
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


def apply_column_masks(
    columns: list[str],
    rows: list[dict[str, Any]],
    masks: Iterable[ColumnMask],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Hide or mask sensitive columns before storing snapshots or exposing rows to LLMs."""
    mask_map = {mask.column.lower(): mask.action for mask in masks}
    hidden = {col for col, action in mask_map.items() if action == "hide"}
    visible_columns = [col for col in columns if col.lower() not in hidden]

    masked_rows: list[dict[str, Any]] = []
    for row in rows:
        new_row: dict[str, Any] = {}
        for col in visible_columns:
            val = row.get(col)
            action = mask_map.get(col.lower())
            if action == "mask_phone":
                val = _mask_phone(val)
            elif action == "mask_id":
                val = _mask_id(val)
            elif action == "hash":
                val = _hash_value(val)
            new_row[col] = val
        masked_rows.append(new_row)
    return visible_columns, masked_rows


def compute_snapshot_hash(columns: list[str], rows: list[Mapping[str, Any]]) -> str:
    """Compute a deterministic SHA-256 digest over column order and row values."""
    normalized_rows = [[row.get(col) for col in columns] for row in rows]
    payload = json.dumps(
        {"columns": columns, "rows": normalized_rows},
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
