"""Studio API routes: datasource table discovery, connection switch, and AI modeling."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from noema.adapters.datasources import SqlAlchemyDatasourceAdapter
from noema.adapters.storage.auth_store import build_default_roles
from noema.agent.modeler import generate_semantic_and_glossary_draft
from noema.api.runtime import RuntimeHolder
from noema.core import (
    Dialect,
    MarkdownDocIndex,
    SemanticDomain,
    TableSchema,
    apply_confirmed_relations,
    dump_semantic_domain,
    sanitize_uploaded_markdown,
    validate_semantic_draft,
)
from noema.core.trusted_assets import InMemoryKnowledgeStore
from noema.demo_presets import build_default_knowledge

logger = logging.getLogger("noema.studio")


class DatasourceProbeRequest(BaseModel):
    """Inspect current active datasource or probe/activate a saved or new URL."""

    url: str = ""
    name: str = ""
    profile_id: str | None = None
    schema_name: str | None = None


class ModelingDraftRequest(BaseModel):
    """Generate SemanticDomain YAML + sanitized glossary Markdown from selected tables."""

    tables: list[str] = Field(min_length=1)
    domain_name: str = ""
    datasource_name: str = Field(default="custom_db", min_length=1)
    raw_doc_text: str = ""
    doc_filename: str = "uploaded_glossary.md"
    schema_name: str | None = None
    datasource_url: str = ""
    confirmed_relations: list[dict[str, Any]] = Field(default_factory=list)


class ModelingPublishRequest(BaseModel):
    """Validate and hot-publish edited semantic YAML and optional glossary Markdown."""

    yaml_text: str = Field(min_length=1)
    glossary_md: str = ""


def _mask_url_label(ds_url: str) -> tuple[Dialect, str]:
    parsed = urlparse(ds_url)
    proto = parsed.scheme.split("+", 1)[0]
    dialect: Dialect = "mysql" if proto.startswith("mysql") else "postgres"
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    db_name = parsed.path.lstrip("/") or "default"
    return dialect, f"{proto} · {host}{port}/{db_name}"


def _inspect_adapter_tables(adapter: Any, schema_name: str | None) -> list[dict[str, Any]]:
    tables = adapter.list_tables(schema=schema_name)
    items: list[dict[str, Any]] = []
    for name in tables[:80]:
        try:
            tbl = adapter.inspect_table(name, schema=schema_name)
            items.append({
                "name": tbl.name,
                "comment": tbl.comment,
                "column_count": len(tbl.columns),
                "columns": [
                    {
                        "name": c.name,
                        "data_type": c.data_type,
                        "comment": c.comment,
                        "primary_key": c.primary_key,
                    }
                    for c in tbl.columns
                ],
            })
        except Exception as exc:  # noqa: BLE001 - continue probing remaining tables
            items.append({"name": name, "comment": f"探测失败: {exc}", "column_count": 0, "columns": []})
    return items


def build_studio_router(holder: RuntimeHolder) -> APIRouter:
    """Create APIRouter for onboarding datasources and AI-assisted semantic modeling."""
    router = APIRouter(prefix="/api/v1/studio", tags=["studio"])

    @router.post("/datasource/inspect")
    def inspect_datasource(payload: DatasourceProbeRequest) -> dict[str, Any]:
        raw_url = payload.url.strip()
        if raw_url:
            dialect, label = _mask_url_label(raw_url)
            temp_adapter = SqlAlchemyDatasourceAdapter(raw_url, dialect=dialect)
            try:
                tables = _inspect_adapter_tables(temp_adapter, payload.schema_name)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"数据源连接或探查失败：{exc}") from exc
            finally:
                temp_adapter.dispose()
            return {"dialect": dialect, "datasource": label, "tables": tables}

        list_fn = getattr(holder.adapter, "list_tables", None)
        inspect_fn = getattr(holder.adapter, "inspect_table", None)
        if not callable(list_fn) or not callable(inspect_fn):
            tables = [
                {
                    "name": ds.table,
                    "comment": ds.description,
                    "column_count": len(ds.dimensions) + len(ds.metrics),
                    "columns": [
                        {"name": d.column, "data_type": d.type, "comment": ", ".join(d.aliases)}
                        for d in ds.dimensions
                    ],
                }
                for ds in holder.domain.datasets
            ]
            return {
                "dialect": holder.adapter.dialect,
                "datasource": holder.datasource_label,
                "tables": tables,
            }
        return {
            "dialect": holder.adapter.dialect,
            "datasource": holder.datasource_label,
            "tables": _inspect_adapter_tables(holder.adapter, payload.schema_name),
        }

    @router.get("/datasources")
    def list_saved_datasources() -> list[dict[str, Any]]:
        return [p.model_dump(mode="json") for p in holder.datasource_store.list_profiles()]

    @router.delete("/datasources/{profile_id}")
    def delete_saved_datasource(profile_id: str) -> dict[str, Any]:
        if not holder.datasource_store.delete_profile(profile_id):
            raise HTTPException(status_code=404, detail=f"未找到数据源 {profile_id!r}")
        return {"ok": True, "id": profile_id}

    @router.post("/datasource/activate")
    def activate_datasource(payload: DatasourceProbeRequest) -> dict[str, Any]:
        raw_url = payload.url.strip()
        if payload.profile_id and not raw_url:
            found = holder.datasource_store.get_profile_url(payload.profile_id)
            if found is None:
                raise HTTPException(status_code=404, detail=f"未找到数据源 {payload.profile_id!r}")
            summary, raw_url = found
            dialect, label = summary.dialect, summary.label
        elif raw_url:
            dialect, label = _mask_url_label(raw_url)
        else:
            raise HTTPException(status_code=400, detail="请提供只读数据库连接 URL 或已保存的数据源 ID。")

        next_adapter = SqlAlchemyDatasourceAdapter(raw_url, dialect=dialect)
        try:
            tables = next_adapter.list_tables(schema=payload.schema_name)
        except Exception as exc:
            next_adapter.dispose()
            raise HTTPException(status_code=400, detail=f"连接测试失败：{exc}") from exc

        if payload.profile_id and not payload.url.strip():
            activated = holder.datasource_store.activate_profile(payload.profile_id)
            assert activated is not None
            profile, _ = activated
        else:
            profile = holder.datasource_store.save_and_activate(
                raw_url, name=payload.name, dialect=dialect, label=label
            )
        dispose_fn = getattr(holder.adapter, "dispose", None)
        holder.adapter, holder.datasource_label = next_adapter, label
        if callable(dispose_fn):
            dispose_fn()
        return {"ok": True, "dialect": dialect, "datasource": label, "table_count": len(tables), "profile": profile.model_dump(mode="json")}

    @router.post("/modeling/draft")
    def generate_modeling_draft(payload: ModelingDraftRequest) -> dict[str, Any]:
        raw_url = payload.datasource_url.strip()
        temp_adapter: SqlAlchemyDatasourceAdapter | None = None
        adapter: Any = holder.adapter
        if raw_url:
            dialect, _ = _mask_url_label(raw_url)
            temp_adapter = SqlAlchemyDatasourceAdapter(raw_url, dialect=dialect)
            adapter = temp_adapter

        inspect_fn = getattr(adapter, "inspect_table", None)
        sample_fn = getattr(adapter, "sample_column_values", None)
        if not callable(inspect_fn):
            raise HTTPException(status_code=400, detail="当前适配器不支持物理表结构探测（如内置 SQLite Demo）。")

        schemas: list[TableSchema] = []
        samples_by_table: dict[str, dict[str, list[str]]] = {}
        try:
            for tbl_name in payload.tables:
                schema = inspect_fn(tbl_name, schema=payload.schema_name)
                schemas.append(schema)
                col_samples: dict[str, list[str]] = {}
                if callable(sample_fn):
                    for col in schema.columns[:14]:
                        if col.primary_key or "int" in col.data_type.lower() or "decimal" in col.data_type.lower():
                            continue
                        try:
                            col_samples[col.name] = sample_fn(tbl_name, col.name, limit=6)
                        except Exception as exc:  # noqa: BLE001 - best-effort sampling
                            logger.debug("Skipping sample for %s.%s: %s", tbl_name, col.name, exc)
                samples_by_table[tbl_name] = col_samples
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"读取表结构失败：{exc}") from exc
        finally:
            if temp_adapter is not None:
                temp_adapter.dispose()

        domain_obj, yaml_text, glossary_md, sanitized, audit, used_llm = generate_semantic_and_glossary_draft(
            llm=holder.orchestrator.llm,
            domain_name=payload.domain_name.strip() or "auto",
            datasource_name=payload.datasource_name,
            dialect=adapter.dialect,
            tables=schemas,
            samples_by_table=samples_by_table,
            raw_doc_text=payload.raw_doc_text,
            doc_filename=payload.doc_filename,
        )
        if payload.confirmed_relations:
            domain_obj = apply_confirmed_relations(domain_obj, payload.confirmed_relations)
            yaml_text = dump_semantic_domain(domain_obj)
            audit = validate_semantic_draft(domain_obj, {t.name: t for t in schemas}, dialect=adapter.dialect)
        return {
            "domain": domain_obj.domain,
            "yaml_text": yaml_text,
            "glossary_md": glossary_md,
            "used_llm": used_llm,
            "sanitized": sanitized.model_dump(mode="json"),
            "audit": audit.model_dump(mode="json"),
        }

    @router.post("/modeling/publish")
    def publish_modeling_draft(payload: ModelingPublishRequest) -> dict[str, Any]:
        try:
            parsed = yaml.safe_load(payload.yaml_text)
            next_domain = SemanticDomain.model_validate(parsed)
            normalized_yaml = dump_semantic_domain(next_domain)
        except (yaml.YAMLError, ValidationError, Exception) as exc:
            raise HTTPException(status_code=400, detail=f"语义模型校验失败：{exc}") from exc

        inspect_fn = getattr(holder.adapter, "inspect_table", None)
        if callable(inspect_fn):
            schema_map: dict[str, TableSchema] = {}
            for ds in next_domain.datasets:
                try:
                    schema_map[ds.table] = inspect_fn(ds.table)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Skipping schema audit for %s: %s", ds.table, exc)
            if schema_map:
                audit = validate_semantic_draft(next_domain, schema_map, dialect=holder.adapter.dialect)
                if not audit.passed:
                    msgs = [f"{i.target}: {i.message}" for i in audit.issues if i.severity == "error"]
                    raise HTTPException(status_code=400, detail=f"物理表门禁校验未通过：{'; '.join(msgs)}")

        holder.domain = next_domain
        holder.store.save_semantic_yaml(next_domain.domain, normalized_yaml)

        if payload.glossary_md.strip():
            safe_md = sanitize_uploaded_markdown(payload.glossary_md, filename="published_glossary.md").cleaned_text
            holder.store.save_glossary(next_domain.domain, safe_md)
            holder.doc_index = MarkdownDocIndex.from_texts([("published_glossary.md", safe_md)])

        knowledge = build_default_knowledge(next_domain)
        promoted = holder.store.list_promoted_examples()
        ds_names = set(next_domain.dataset_map().keys())
        matching = tuple(ex for ex in promoted if ex.contract.dataset in ds_names)
        holder.orchestrator.knowledge = InMemoryKnowledgeStore(
            trusted_assets=knowledge.trusted_assets,
            golden_examples=(*knowledge.golden_examples, *matching),
        )
        for role in build_default_roles(next_domain):
            if role.role_id != "ADMIN":
                holder.role_store.save_role(role)

        return {"ok": True, "domain": next_domain.domain, "yaml_text": normalized_yaml}

    @router.get("/glossary")
    def get_active_glossary() -> dict[str, Any]:
        chunks = [
            {"source": c.source, "heading": c.heading, "content": c.content}
            for c in holder.doc_index.chunks
        ]
        raw_md = "\n\n".join(f"## {c['heading']}\n\n{c['content']}" for c in chunks)
        return {"domain": holder.domain.domain, "glossary_md": raw_md, "chunks": chunks}

    return router
