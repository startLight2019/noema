"""Mutable runtime state container shared across API and governance routers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from noema.adapters.interfaces import AuditSink
from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.adapters.storage.board_store import SqliteBoardStore
from noema.adapters.storage.datasource_store import SqliteDatasourceStore
from noema.adapters.storage.session_store import SqliteSessionStore
from noema.adapters.storage.sqlite_store import SqliteGovernanceStore
from noema.agent.diagnostics import TraceRecorder
from noema.agent.orchestrator import NoemaOrchestrator
from noema.core.doc_search import MarkdownDocIndex
from noema.core.executor import ReadOnlyExecutor
from noema.core.models import SemanticDomain
from noema.core.trusted_assets import GoldenExample, InMemoryKnowledgeStore

if TYPE_CHECKING:
    from noema.api.pulse_scheduler import PulseScheduler


@dataclass
class RuntimeHolder:
    """Holds live domain semantics, model selection, docs, board, knowledge, and governance."""

    orchestrator: NoemaOrchestrator
    domain: SemanticDomain
    adapter: ReadOnlyExecutor
    store: SqliteGovernanceStore
    board_store: SqliteBoardStore = field(default_factory=SqliteBoardStore)
    doc_index: MarkdownDocIndex = field(default_factory=MarkdownDocIndex)
    llm_mode: Literal["llm", "demo"] = "demo"
    available_models: list[str] = field(default_factory=list)
    active_model: str = "RuleBasedDemoLlm"
    trace_recorder: TraceRecorder = field(default_factory=TraceRecorder)
    datasource_label: str = "sqlite · demo_sales.db"
    role_store: SqliteRoleAuthStore = field(default_factory=SqliteRoleAuthStore)
    datasource_store: SqliteDatasourceStore = field(default_factory=SqliteDatasourceStore)
    session_store: SqliteSessionStore = field(default_factory=SqliteSessionStore)
    audit_store: AuditSink = field(default_factory=SqliteAuditStore)
    auth_mode: Literal["dev", "jwt"] = "dev"
    pulse_scheduler: PulseScheduler | None = None

    def append_golden_example(self, example: GoldenExample) -> None:
        """Persist a promoted golden example and refresh the in-memory knowledge store."""
        self.store.save_promoted_example(example)
        current = self.orchestrator.knowledge
        updated = InMemoryKnowledgeStore(
            trusted_assets=current.trusted_assets,
            golden_examples=(*current.golden_examples, example),
        )
        self.orchestrator.knowledge = updated

    def switch_active_model(self, model_name: str) -> None:
        """Switch active LLM model when running in llm mode."""
        if self.llm_mode != "llm":
            raise ValueError("Model switching is unavailable in zero-config demo mode.")
        if model_name not in self.available_models:
            raise ValueError(f"Unsupported model {model_name!r}; allowed: {self.available_models}")
        switch_fn = getattr(self.orchestrator.llm, "switch_model", None)
        if callable(switch_fn):
            switch_fn(model_name)
        else:
            self.orchestrator.llm.model = model_name  # type: ignore[attr-defined]
        self.active_model = model_name
