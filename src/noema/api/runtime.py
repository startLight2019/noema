"""Mutable runtime state container shared across API and governance routers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from noema.adapters.interfaces import AuditSink, SessionStore
from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.adapters.storage.board_store import SqliteBoardStore
from noema.adapters.storage.datasource_store import SqliteDatasourceStore
from noema.adapters.storage.llm_store import SqliteLlmStore
from noema.adapters.storage.session_store import SqliteSessionStore
from noema.adapters.storage.sqlite_store import SqliteGovernanceStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.diagnostics import TraceRecorder
from noema.agent.llm import OpenAICompatibleClient
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.freshness import FreshnessCache
from noema.api.pulse_scheduler import PulseScheduler
from noema.api.rate_limit import RateLimiter
from noema.core.doc_search import MarkdownDocIndex
from noema.core.executor import ReadOnlyExecutor
from noema.core.models import SemanticDomain
from noema.core.trusted_assets import GoldenExample, InMemoryKnowledgeStore
from noema.demo_presets import build_default_knowledge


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
    llm_store: SqliteLlmStore = field(default_factory=SqliteLlmStore)
    env_llm_configs: dict[str, tuple[str, str]] = field(default_factory=dict)
    session_store: SessionStore = field(default_factory=SqliteSessionStore)
    audit_store: AuditSink = field(default_factory=SqliteAuditStore)
    auth_mode: Literal["dev", "jwt"] = "dev"
    jwt_secret: str = ""
    workspace_mode: Literal["clean", "demo"] = "clean"
    workspace_manager: Any = None
    pulse_scheduler: PulseScheduler | None = None
    rate_limiter: RateLimiter = field(default_factory=RateLimiter.from_env)
    freshness_cache: FreshnessCache = field(default_factory=FreshnessCache)

    def append_golden_example(self, example: GoldenExample) -> None:
        """Persist a promoted golden example and refresh the in-memory knowledge store."""
        self.store.save_promoted_example(example)
        current = self.orchestrator.knowledge
        updated = InMemoryKnowledgeStore(
            trusted_assets=current.trusted_assets,
            golden_examples=(*current.golden_examples, example),
            retriever=current.retriever,
        )
        self.orchestrator.knowledge = updated

    def sync_domain_knowledge(self) -> None:
        """Rebuild trusted assets and matching promoted examples for the active domain."""
        base_k = build_default_knowledge(self.domain)
        promoted = self.store.list_promoted_examples()
        ds_names = set(self.domain.dataset_map().keys())
        matching = tuple(ex for ex in promoted if ex.contract.dataset in ds_names)
        self.orchestrator.knowledge = InMemoryKnowledgeStore(
            trusted_assets=base_k.trusted_assets,
            golden_examples=(*base_k.golden_examples, *matching),
            retriever=self.orchestrator.knowledge.retriever,
        )

    def list_llm_configs(self) -> list[dict[str, Any]]:
        """Return merged LLM configs with .env entries listed first as read-only."""
        items: list[dict[str, Any]] = [
            {
                "id": f"env:{m}",
                "name": m,
                "model": m,
                "base_url": base_url,
                "source": "env",
                "readonly": True,
                "overridden_by_env": False,
                "is_active": self.llm_mode == "llm" and self.active_model == m,
                "updated_at": "",
            }
            for m, (base_url, _) in self.env_llm_configs.items()
        ]
        for p in self.llm_store.list_profiles():
            overridden = p.model in self.env_llm_configs
            items.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "model": p.model,
                    "base_url": p.base_url,
                    "source": "ui",
                    "readonly": False,
                    "overridden_by_env": overridden,
                    "is_active": self.llm_mode == "llm" and not overridden and self.active_model == p.model,
                    "updated_at": p.updated_at,
                }
            )
        return items

    def sync_llm_runtime(self, preferred_model: str | None = None) -> None:
        """Merge .env (priority) and UI-saved LLM configs and activate the best match."""
        env_models = list(self.env_llm_configs.keys())
        ui_profiles = self.llm_store.list_profiles()
        ui_models = [p.model for p in ui_profiles if p.model not in self.env_llm_configs]
        merged = list(dict.fromkeys([*env_models, *ui_models]))
        self.available_models = merged
        if not merged:
            self.orchestrator.llm = RuleBasedDemoLlm()
            self.llm_mode = "demo"
            self.active_model = "RuleBasedDemoLlm"
            return

        active_ui = self.llm_store.get_active_secret()
        ui_active_model = active_ui[0].model if active_ui else None
        candidates = [preferred_model, self.active_model, env_models[0] if env_models else None, ui_active_model, merged[0]]
        target = next((c for c in candidates if c and c in merged), merged[0])
        self.llm_mode = "llm"
        self.switch_active_model(target)

    def switch_active_model(self, model_name: str) -> None:
        """Switch active LLM model across .env and UI-saved endpoints."""
        if model_name not in self.available_models:
            if self.llm_mode != "llm":
                raise ValueError("Model switching is unavailable in zero-config demo mode.")
            raise ValueError(f"Unsupported model {model_name!r}; allowed: {self.available_models}")

        if model_name in self.env_llm_configs:
            base_url, api_key = self.env_llm_configs[model_name]
            self.orchestrator.llm = OpenAICompatibleClient(base_url=base_url, api_key=api_key, model=model_name)
            self.llm_store.clear_active()
            self.llm_mode = "llm"
            self.active_model = model_name
            return

        ui_secret = self.llm_store.get_by_model_secret(model_name)
        if ui_secret is not None:
            summary, api_key = ui_secret
            self.orchestrator.llm = OpenAICompatibleClient(
                base_url=summary.base_url, api_key=api_key, model=summary.model
            )
            self.llm_store.activate_model(summary.model)
            self.llm_mode = "llm"
            self.active_model = summary.model
            return

        if self.llm_mode != "llm":
            raise ValueError("Model switching is unavailable in zero-config demo mode.")
        switch_fn = getattr(self.orchestrator.llm, "switch_model", None)
        if callable(switch_fn):
            switch_fn(model_name)
        else:
            self.orchestrator.llm.model = model_name  # type: ignore[attr-defined]
        self.active_model = model_name
