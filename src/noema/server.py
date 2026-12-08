"""Zero-config Noema server entrypoint supporting SQLite demo DB or live MySQL/PG."""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import uvicorn
import yaml
from fastapi import FastAPI

from noema.adapters.auth_jwt import build_runtime_auth
from noema.adapters.datasources import SqlAlchemyDatasourceAdapter
from noema.adapters.interfaces import AuditSink, discover_plugins
from noema.adapters.storage import (
    SqliteAuditStore,
    SqliteBoardStore,
    SqliteDatasourceStore,
    SqliteGovernanceStore,
    SqliteSessionStore,
)
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.adapters.storage.llm_store import SqliteLlmStore
from noema.adapters.vector_retriever import build_runtime_retriever
from noema.agent import (
    LlmClient,
    NoemaOrchestrator,
    OpenAICompatibleClient,
    RuleBasedDemoLlm,
    TraceRecorder,
)
from noema.api import create_app
from noema.core import (
    Dialect,
    InMemoryKnowledgeStore,
    MarkdownDocIndex,
    ReadOnlyExecutor,
    SemanticDomain,
    load_semantic_domain,
)
from noema.demo_presets import build_default_knowledge, default_pulse_rule, resolve_glossary_files

_ROOT = Path(__file__).resolve().parents[2]
_DEMO_YAML = _ROOT / "examples" / "demo" / "sales_domain.yaml"
_DEMO_GLOSSARY = _ROOT / "examples" / "demo" / "business_glossary.md"

_SEED_ROWS = [
    ("ORD-1001", "2026-01-10", "华东", "线上", 1200.00, "13811112222", 700.00),
    ("ORD-1002", "2026-01-15", "华东", "线上", 800.00, "13811113333", 450.00),
    ("ORD-1003", "2026-01-20", "华东", "线下", 1500.00, "13811114444", 900.00),
    ("ORD-1004", "2026-02-05", "华东", "线上", 2100.00, "13811115555", 1200.00),
    ("ORD-1005", "2026-02-12", "华北", "线上", 950.00, "13922221111", 500.00),
    ("ORD-1006", "2026-02-18", "华北", "线下", 1350.00, "13922223333", 800.00),
    ("ORD-1007", "2026-03-02", "华南", "线上", 1800.00, "13733331111", 1000.00),
    ("ORD-1008", "2026-03-09", "华南", "大客户", 3200.00, "13733332222", 1800.00),
    ("ORD-1009", "2026-03-14", "西南", "线上", 600.00, "13644441111", 350.00),
    ("ORD-1010", "2026-03-22", "华东", "大客户", 4000.00, "13811116666", 2300.00),
    ("ORD-1011", "2026-04-01", "华东", "线上", 500.00, "13811117777", 280.00),
    ("ORD-1012", "2026-04-08", "华北", "大客户", 2500.00, "13922224444", 1400.00),
]


def _sqlite_date_trunc(grain: str, raw_date: str | None) -> str | None:
    if not raw_date:
        return None
    d = date.fromisoformat(str(raw_date)[:10])
    if grain == "year":
        return f"{d.year:04d}-01-01"
    if grain == "quarter":
        q_month = ((d.month - 1) // 3) * 3 + 1
        return f"{d.year:04d}-{q_month:02d}-01"
    if grain == "month":
        return f"{d.year:04d}-{d.month:02d}-01"
    return d.isoformat()


class SqliteDemoAdapter:
    """Zero-config SQLite demo adapter implementing ReadOnlyExecutor."""

    dialect: Dialect = "postgres"

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dws_sales_order (
                    order_id TEXT PRIMARY KEY,
                    order_dt TEXT NOT NULL,
                    region_name TEXT NOT NULL,
                    sales_channel TEXT NOT NULL,
                    pay_amount REAL NOT NULL,
                    phone TEXT NOT NULL,
                    secret_cost REAL NOT NULL
                )
                """
            )
            conn.execute("DELETE FROM dws_sales_order")
            conn.executemany(
                "INSERT INTO dws_sales_order VALUES (?, ?, ?, ?, ?, ?, ?)",
                _SEED_ROWS,
            )
            conn.commit()

    def execute_read_only(self, sql: str) -> tuple[list[str], list[dict[str, Any]]]:
        with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
            conn.create_function("DATE_TRUNC", 2, _sqlite_date_trunc)
            cur = conn.execute(sql)
            cols = [desc[0] for desc in cur.description or ()]
            rows = [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]
            return cols, rows


def load_dotenv(env_path: Path) -> None:
    """Load key=value pairs from a local .env file without overriding process env."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and not os.environ.get(key):
            os.environ[key] = value


def _select_llm(
    llm_store: SqliteLlmStore | None = None,
) -> tuple[LlmClient, Literal["llm", "demo"], list[str], str, dict[str, tuple[str, str]]]:
    api_key = os.environ.get("NOEMA_LLM_API_KEY", "").strip()
    base_url = os.environ.get("NOEMA_LLM_BASE_URL", "").strip().rstrip("/")
    raw_models = [m.strip() for m in os.environ.get("NOEMA_LLM_MODELS", "").split(",") if m.strip()]
    default_model = os.environ.get("NOEMA_LLM_MODEL", "").strip() or (raw_models[0] if raw_models else "")
    env_configs: dict[str, tuple[str, str]] = {}
    if api_key and base_url and default_model:
        env_configs = {m: (base_url, api_key) for m in dict.fromkeys([default_model, *raw_models])}
    ui_models = [p.model for p in (llm_store.list_profiles() if llm_store else []) if p.model not in env_configs]
    merged = list(dict.fromkeys([*env_configs.keys(), *ui_models]))
    if env_configs:
        return OpenAICompatibleClient(base_url=base_url, api_key=api_key, model=default_model), "llm", merged, default_model, env_configs
    if llm_store is not None and ui_models:
        try:
            active_ui = llm_store.get_active_secret() or llm_store.get_by_model_secret(ui_models[0])
            if active_ui is not None:
                summary, saved_key = active_ui
                return OpenAICompatibleClient(base_url=summary.base_url, api_key=saved_key, model=summary.model), "llm", merged, summary.model, env_configs
        except ValueError as exc:
            logging.getLogger("noema.server").warning("已忽略损坏的持久化大模型凭证：%s", exc)
    return RuleBasedDemoLlm(), "demo", [], "RuleBasedDemoLlm", env_configs


def _select_adapter(
    data_dir: Path, datasource_store: SqliteDatasourceStore | None = None
) -> tuple[ReadOnlyExecutor, str]:
    if datasource_store is not None:
        try:
            active = datasource_store.get_active_url()
        except ValueError as exc:
            logging.getLogger("noema.server").warning("已忽略损坏的持久化数据源凭证：%s", exc)
            active = None
        if active is not None:
            summary, saved_url = active
            try:
                cand = SqlAlchemyDatasourceAdapter(saved_url, dialect=summary.dialect)
                cand.list_tables()
                return cand, summary.label
            except Exception as exc:  # noqa: BLE001 - fall back to .env/demo on unreachable saved DB
                logging.getLogger("noema.server").warning(
                    "恢复持久化数据源 %s 失败，已回退默认配置：%s", summary.label, exc
                )
    ds_url = os.environ.get("NOEMA_DATASOURCE_URL", "").strip()
    if ds_url:
        dialect: Dialect = "mysql" if ds_url.startswith("mysql") else "postgres"
        return SqlAlchemyDatasourceAdapter(ds_url, dialect=dialect), _format_datasource_label(
            ds_url, data_dir
        )
    return SqliteDemoAdapter(data_dir / "demo_sales.db"), "sqlite · demo_sales.db"


def _format_datasource_label(ds_url: str, data_dir: Path) -> str:
    if not ds_url:
        return f"sqlite · {(data_dir / 'demo_sales.db').name}"
    parsed = urlparse(ds_url)
    proto = parsed.scheme.split("+", 1)[0]
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.path.lstrip("/") or "default"
    return f"{proto} · {host}{port}/{db_name}"


def build_runtime_app(
    *,
    data_dir: Path | None = None,
    env_path: Path | None = None,
) -> FastAPI:
    """Build the runnable Noema FastAPI application with governance storage."""
    load_dotenv(env_path if env_path is not None else (_ROOT / ".env"))
    active_dir = data_dir or (_ROOT / "data")
    domain_path = Path(os.environ.get("NOEMA_DOMAIN_YAML", str(_DEMO_YAML)))
    store = SqliteGovernanceStore(str(active_dir / "noema_governance.db"))
    latest_semantic = store.load_latest_semantic_yaml()
    if latest_semantic is not None:
        domain = SemanticDomain.model_validate(yaml.safe_load(latest_semantic[1]))
    else:
        domain = load_semantic_domain(domain_path)
        override_yaml = store.load_semantic_yaml(domain.domain)
        if override_yaml:
            domain = SemanticDomain.model_validate(yaml.safe_load(override_yaml))

    retriever = build_runtime_retriever()
    knowledge = build_default_knowledge(domain)
    promoted = store.list_promoted_examples()
    ds_names = set(domain.dataset_map().keys())
    matching = tuple(ex for ex in promoted if ex.contract.dataset in ds_names)
    if matching or retriever is not None:
        knowledge = InMemoryKnowledgeStore(
            trusted_assets=knowledge.trusted_assets,
            golden_examples=(*knowledge.golden_examples, *matching),
            retriever=retriever,
        )

    llm_store = SqliteLlmStore(str(active_dir / "noema_llms.db"))
    llm_client, llm_mode, available_models, active_model, env_llm_configs = _select_llm(llm_store)
    orchestrator = NoemaOrchestrator(llm=llm_client, knowledge=knowledge)
    datasource_store = SqliteDatasourceStore(str(active_dir / "noema_datasources.db"))
    adapter, datasource_label = _select_adapter(active_dir, datasource_store)
    trace_recorder = TraceRecorder(active_dir / "noema_traces.jsonl")
    override_glossary = store.load_glossary(domain.domain)
    if override_glossary:
        doc_index = MarkdownDocIndex.from_texts(
            [("published_glossary.md", override_glossary)], retriever=retriever
        )
    else:
        doc_index = MarkdownDocIndex.from_files(
            resolve_glossary_files(domain_path, _DEMO_GLOSSARY), retriever=retriever
        )
    board_store = SqliteBoardStore(str(active_dir / "noema_board.db"))
    role_store = SqliteRoleAuthStore(str(active_dir / "noema_roles.db"), domain=domain)
    session_store = SqliteSessionStore(str(active_dir / "noema_sessions.db"))
    audit_plugins = discover_plugins("noema.audit_sinks")
    audit_plugin = os.environ.get("NOEMA_AUDIT_PLUGIN", "").strip()
    audit_store: AuditSink = (
        audit_plugins[audit_plugin]()
        if audit_plugin and audit_plugin in audit_plugins
        else SqliteAuditStore(str(active_dir / "noema_audit.db"))
    )
    auth_provider, auth_mode = build_runtime_auth(role_store)
    ds_names = set(domain.dataset_map().keys())
    if not any(r.dataset in ds_names for r in board_store.list_rules()):
        preset_rule = default_pulse_rule(domain)
        if preset_rule is not None:
            board_store.save_rule(preset_rule)
    logging.getLogger("noema.server").info(
        "[BOOT] 加载完成 domain=%s datasets=%d datasource=%s(%s) llm=%s(%s) auth=%s",
        domain.domain, len(domain.datasets), datasource_label, adapter.dialect, llm_mode, active_model, auth_mode,
    )
    return create_app(
        orchestrator=orchestrator, domain=domain, adapter=adapter, auth_provider=auth_provider,
        store=store, board_store=board_store, doc_index=doc_index, llm_mode=llm_mode,
        available_models=available_models, active_model=active_model, trace_recorder=trace_recorder,
        datasource_label=datasource_label, role_store=role_store, datasource_store=datasource_store,
        llm_store=llm_store, env_llm_configs=env_llm_configs, session_store=session_store,
        audit_store=audit_store, auth_mode=auth_mode,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    load_dotenv(_ROOT / ".env")
    host = os.environ.get("NOEMA_HOST", "127.0.0.1")
    port = int(os.environ.get("NOEMA_PORT", "8088"))
    app = build_runtime_app()
    holder = app.state.holder
    logging.getLogger("noema.server").info(
        "[BOOT] Noema 启动: url=http://%s:%d domain=%s datasource=%s dialect=%s model=%s",
        host, port, holder.domain.domain, holder.datasource_label, holder.adapter.dialect, holder.active_model,
    )
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
