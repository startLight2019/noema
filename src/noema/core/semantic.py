"""Bidirectional YAML loading, validation, and serialization for semantic domains."""

from pathlib import Path

import yaml
from pydantic import ValidationError

from noema.core.errors import ContractValidationError
from noema.core.models import SemanticDomain


def _validate_uniqueness(domain: SemanticDomain) -> None:
    seen_datasets: set[str] = set()
    seen_tables: set[str] = set()
    for ds in domain.datasets:
        if ds.name in seen_datasets:
            raise ContractValidationError(f"Duplicate dataset name: {ds.name}")
        seen_datasets.add(ds.name)

        table_key = ds.table.lower()
        if table_key in seen_tables:
            raise ContractValidationError(f"Duplicate physical table mapping: {ds.table}")
        seen_tables.add(table_key)

        dim_names = [d.name for d in ds.dimensions]
        if len(dim_names) != len(set(dim_names)):
            raise ContractValidationError(f"Duplicate dimension name in dataset {ds.name}")

        metric_names = [m.name for m in ds.metrics]
        if len(metric_names) != len(set(metric_names)):
            raise ContractValidationError(f"Duplicate metric name in dataset {ds.name}")

        overlap = set(dim_names) & set(metric_names)
        if overlap:
            raise ContractValidationError(
                f"Name collision between dimensions and metrics in {ds.name}: {sorted(overlap)}"
            )


def load_semantic_domain(path: Path) -> SemanticDomain:
    """Load and validate a YAML semantic domain file."""
    raw_text = Path(path).read_text(encoding="utf-8")
    payload = yaml.safe_load(raw_text)
    if not isinstance(payload, dict):
        raise ContractValidationError("Semantic YAML root must be a mapping.")
    try:
        domain = SemanticDomain.model_validate(payload)
    except ValidationError as exc:
        raise ContractValidationError(f"Invalid semantic domain YAML: {exc}") from exc
    _validate_uniqueness(domain)
    return domain


def dump_semantic_domain(domain: SemanticDomain) -> str:
    """Serialize a SemanticDomain cleanly into deterministic YAML."""
    _validate_uniqueness(domain)
    data = domain.model_dump(mode="json")
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
