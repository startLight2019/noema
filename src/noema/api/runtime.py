"""Mutable runtime state container shared across API and governance routers."""

from __future__ import annotations

from dataclasses import dataclass

from noema.adapters.storage.sqlite_store import SqliteGovernanceStore
from noema.agent.orchestrator import NoemaOrchestrator
from noema.core.executor import ReadOnlyExecutor
from noema.core.models import SemanticDomain
from noema.core.trusted_assets import GoldenExample, InMemoryKnowledgeStore


@dataclass
class RuntimeHolder:
    """Holds live domain semantics, knowledge store, and governance persistence."""

    orchestrator: NoemaOrchestrator
    domain: SemanticDomain
    adapter: ReadOnlyExecutor
    store: SqliteGovernanceStore

    def append_golden_example(self, example: GoldenExample) -> None:
        """Persist a promoted golden example and refresh the in-memory knowledge store."""
        self.store.save_promoted_example(example)
        current = self.orchestrator.knowledge
        updated = InMemoryKnowledgeStore(
            trusted_assets=current.trusted_assets,
            golden_examples=(*current.golden_examples, example),
        )
        self.orchestrator.knowledge = updated
