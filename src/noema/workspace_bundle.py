"""Workspace bundle builder isolating clean user storage from the demo sandbox."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml

from noema.adapters.datasources import SqlAlchemyDatasourceAdapter
from noema.adapters.interfaces import AuditSink, SessionStore
from noema.adapters.storage import (
    SqliteBoardStore,
    SqliteDatasourceStore,
    SqliteGovernanceStore,
    build_runtime_persistence,
)
from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.adapters.storage.session_store import SqliteSessionStore
from noema.agent.diagnostics import TraceRecorder
from noema.core import (
    Dialect,
    InMemoryKnowledgeStore,
    MarkdownDocIndex,
    ReadOnlyExecutor,
    SemanticDomain,
    load_semantic_domain,
)
from noema.demo_presets import (
    SqliteDemoAdapter,
    build_default_knowledge,
    default_pulse_rule,
    resolve_glossary_files,
)

_ROOT = Path(__file__).resolve().parents[2]
_DEMO_YAML = _ROOT / "examples" / "demo" / "sales_domain.yaml"
_DEMO_GLOSSARY = _ROOT / "examples" / "demo" / "business_glossary.md"
_logger = logging.getLogger("noema.workspace")

EMPTY_DOMAIN = SemanticDomain(
    version=1,
    domain="workspace",
    description="当前为干净的空白工作区，尚未接入业务数据。",
    datasets=(),
)


class UnconfiguredAdapter:
    """Placeholder ReadOnlyExecutor used in clean mode before a real datasource is connected."""

    dialect: Dialect = "postgres"
    is_configured: bool = False

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        del sql
        raise RuntimeError(
            "尚未接入业务数据源，请先前往「治理台 → 数据接入与建模」连接数据库，或点击「一键试用演示沙箱」。"
        )


@dataclass
class WorkspaceBundle:
    """Isolated runtime stores, domain semantics, and adapter for one workspace mode."""

    mode: Literal["clean", "demo"]
    domain: SemanticDomain
    adapter: ReadOnlyExecutor
    datasource_label: str
    store: SqliteGovernanceStore
    board_store: SqliteBoardStore
    doc_index: MarkdownDocIndex
    knowledge: InMemoryKnowledgeStore
    role_store: SqliteRoleAuthStore
    session_store: SessionStore
    audit_store: AuditSink
    trace_recorder: TraceRecorder
    persistence_backend: str


def format_datasource_label(ds_url: str) -> str:
    """Format a safe human-readable datasource label without credentials."""
    if not ds_url:
        return ""
    parsed = urlparse(ds_url)
    proto = parsed.scheme.split("+", 1)[0]
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.path.lstrip("/") or "default"
    return f"{proto} · {host}{port}/{db_name}"


def select_clean_adapter(datasource_store: SqliteDatasourceStore) -> tuple[ReadOnlyExecutor, str]:
    """Select persisted or env-configured user datasource, else return UnconfiguredAdapter."""
    try:
        active = datasource_store.get_active_url()
    except ValueError as exc:
        _logger.warning("已忽略损坏的持久化数据源凭证：%s", exc)
        active = None
    if active is not None:
        summary, saved_url = active
        try:
            cand = SqlAlchemyDatasourceAdapter(saved_url, dialect=summary.dialect)
            cand.list_tables()
            return cand, summary.label
        except Exception as exc:  # noqa: BLE001 - fall back to .env/unconfigured on unreachable DB
            _logger.warning("恢复持久化数据源 %s 失败，已回退默认配置：%s", summary.label, exc)

    ds_url = os.environ.get("NOEMA_DATASOURCE_URL", "").strip()
    if ds_url:
        dialect: Dialect = "mysql" if ds_url.startswith("mysql") else "postgres"
        return SqlAlchemyDatasourceAdapter(ds_url, dialect=dialect), format_datasource_label(ds_url)
    return UnconfiguredAdapter(), ""


def _build_knowledge_for_domain(
    domain: SemanticDomain, store: SqliteGovernanceStore, retriever: Any
) -> InMemoryKnowledgeStore:
    if not domain.datasets:
        return InMemoryKnowledgeStore(retriever=retriever)
    base_k = build_default_knowledge(domain)
    promoted = store.list_promoted_examples()
    ds_names = set(domain.dataset_map().keys())
    matching = tuple(ex for ex in promoted if ex.contract.dataset in ds_names)
    return InMemoryKnowledgeStore(
        trusted_assets=base_k.trusted_assets,
        golden_examples=(*base_k.golden_examples, *matching),
        retriever=retriever,
    )


def _load_clean_domain_and_docs(
    store: SqliteGovernanceStore, retriever: Any
) -> tuple[SemanticDomain, MarkdownDocIndex]:
    latest = store.load_latest_semantic_yaml()
    if latest is not None:
        domain = SemanticDomain.model_validate(yaml.safe_load(latest[1]))
        override_glossary = store.load_glossary(domain.domain)
        doc_index = (
            MarkdownDocIndex.from_texts([("published_glossary.md", override_glossary)], retriever=retriever)
            if override_glossary
            else MarkdownDocIndex(retriever=retriever)
        )
        return domain, doc_index

    env_domain = os.environ.get("NOEMA_DOMAIN_YAML", "").strip()
    if env_domain:
        domain_path = Path(env_domain)
        if not domain_path.exists():
            _logger.warning("忽略不存在的 NOEMA_DOMAIN_YAML 路径：%s", domain_path)
            return EMPTY_DOMAIN, MarkdownDocIndex(retriever=retriever)
        domain = load_semantic_domain(domain_path)
        override_yaml = store.load_semantic_yaml(domain.domain)
        if override_yaml:
            domain = SemanticDomain.model_validate(yaml.safe_load(override_yaml))
        override_glossary = store.load_glossary(domain.domain)
        doc_index = (
            MarkdownDocIndex.from_texts([("published_glossary.md", override_glossary)], retriever=retriever)
            if override_glossary
            else MarkdownDocIndex.from_files(resolve_glossary_files(domain_path), retriever=retriever)
        )
        return domain, doc_index

    return EMPTY_DOMAIN, MarkdownDocIndex(retriever=retriever)


def build_workspace_bundle(
    mode: Literal["clean", "demo"],
    *,
    data_dir: Path,
    datasource_store: SqliteDatasourceStore,
    retriever: Any = None,
) -> WorkspaceBundle:
    """Assemble isolated runtime stores and semantics for either clean or demo mode."""
    if mode == "demo":
        sandbox_dir = data_dir / "demo_sandbox"
        store = SqliteGovernanceStore(str(sandbox_dir / "noema_governance.db"))
        latest = store.load_latest_semantic_yaml()
        if latest is not None:
            domain = SemanticDomain.model_validate(yaml.safe_load(latest[1]))
        else:
            domain = load_semantic_domain(_DEMO_YAML)
            override_yaml = store.load_semantic_yaml(domain.domain)
            if override_yaml:
                domain = SemanticDomain.model_validate(yaml.safe_load(override_yaml))
        override_glossary = store.load_glossary(domain.domain)
        doc_index = (
            MarkdownDocIndex.from_texts([("published_glossary.md", override_glossary)], retriever=retriever)
            if override_glossary
            else MarkdownDocIndex.from_files(
                resolve_glossary_files(_DEMO_YAML, _DEMO_GLOSSARY), retriever=retriever
            )
        )
        knowledge = _build_knowledge_for_domain(domain, store, retriever)
        adapter: ReadOnlyExecutor = SqliteDemoAdapter(sandbox_dir / "demo_sales.db")
        board_store = SqliteBoardStore(str(sandbox_dir / "noema_board.db"))
        ds_names = set(domain.dataset_map().keys())
        if not any(r.dataset in ds_names for r in board_store.list_rules()):
            preset_rule = default_pulse_rule(domain)
            if preset_rule is not None:
                board_store.save_rule(preset_rule)
        role_store = SqliteRoleAuthStore(
            str(sandbox_dir / "noema_roles.db"), domain=domain, include_demo_roles=True
        )
        return WorkspaceBundle(
            mode="demo",
            domain=domain,
            adapter=adapter,
            datasource_label="sqlite · demo_sales.db",
            store=store,
            board_store=board_store,
            doc_index=doc_index,
            knowledge=knowledge,
            role_store=role_store,
            session_store=SqliteSessionStore(str(sandbox_dir / "noema_sessions.db")),
            audit_store=SqliteAuditStore(str(sandbox_dir / "noema_audit.db")),
            trace_recorder=TraceRecorder(sandbox_dir / "noema_traces.jsonl"),
            persistence_backend="sqlite",
        )

    store = SqliteGovernanceStore(str(data_dir / "noema_governance.db"))
    domain, doc_index = _load_clean_domain_and_docs(store, retriever)
    knowledge = _build_knowledge_for_domain(domain, store, retriever)
    adapter, datasource_label = select_clean_adapter(datasource_store)
    board_store = SqliteBoardStore(str(data_dir / "noema_board.db"))
    role_store = SqliteRoleAuthStore(
        str(data_dir / "noema_roles.db"), domain=domain, include_demo_roles=False
    )
    session_store, audit_store, persistence_backend = build_runtime_persistence(data_dir)
    return WorkspaceBundle(
        mode="clean",
        domain=domain,
        adapter=adapter,
        datasource_label=datasource_label,
        store=store,
        board_store=board_store,
        doc_index=doc_index,
        knowledge=knowledge,
        role_store=role_store,
        session_store=session_store,
        audit_store=audit_store,
        trace_recorder=TraceRecorder(data_dir / "noema_traces.jsonl"),
        persistence_backend=persistence_backend,
    )
