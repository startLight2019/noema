# Changelog

All notable changes to Noema are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-08

First public GitHub release — Enterprise-ready governed Data Agent & ChatBI engine.

### Added
- **Dual-Track Security Kernel (`noema.core`)**: Contract-first Track A compilation (`QueryContract` + `sqlglot` AST dialect transpilation + merged row-level policies + column masking) and fail-closed Track B AST exploratory SQL escape hatch (`compile_exploratory`).
- **Multi-Step Why Attribution & Verification**: Automatic non-time dimension drill-down, additive delta decomposition (`ΣΔ`), mathematical claims verification, and Markdown business glossary citation indexing.
- **Deterministic Insights, Follow-Ups & Chart Recommendation**: Rule-based data narrative summaries (`core/insights.py`), context-aware 3-chip follow-up suggestions, and intent-driven chart recommendations (`bar` / `barh` / `funnel` / `line` / `pie` / `table`).
- **Visual Governance Workbench & Studio**:
  - Three-group governance navigation, workspace posture bar, expandable domain metric/dimension glossary, physical data freshness probe (`GET /api/v1/datasource/freshness`), and SSE stream cancellation.
  - Database introspection (MySQL / PostgreSQL), zero-FK cross-table relation discovery with overlap validation, `.docx` / `.md` prompt-injection sanitization, AI semantic draft generation, live YAML ↔ runtime publishing, and version rollback.
  - Confirmation dialogs for destructive operations (`ConfirmDialog`) and full keyboard + screen-reader accessibility across `⌘K` Command Palette, `@` mention autocomplete, sorted tables, and drawers.
- **Bento Live Board & Pulse Monitoring**: Contract-driven pinned cards with RLS enforcement, configurable anomaly threshold rules, background scheduler, and WeCom / Feishu / Webhook alerting.
- **Enterprise Auth, Embed Distribution & Persistence**:
  - OIDC / OAuth2 auth plugin (`noema.auth_providers` via `entry_points`), JWKS caching/rotation, JWT secret rotation & `/api/v1/auth/refresh`.
  - Restricted Embed JWT (`routes_embed.py`), origin allowlist check, `/embed.js` loader, `/embed` compact view, and UI embed generator.
  - Optional PostgreSQL backend (`pg_audit_store.py`, `pg_session_store.py`) auto-enabled via `NOEMA_PG_DSN` with reserved `workspace_id` columns and indexes per [`docs/MULTI_TENANT_RFC.md`](docs/MULTI_TENANT_RFC.md).
  - Optional embedding/vector retriever plugin architecture (`noema.retrievers` `entry_points`, zero extra required dependencies by default).
- **Open Ecosystem & Sidecar**:
  - Standard MCP Server (`noema-mcp`, `python -m noema.mcp`) supporting `stdio`, `streamable-http`, and `sse`, plus A2A agent discovery (`/.well-known/agent.json`), Python SDK (`noema.sdk.NoemaClient`), interactive CLI TUI (`python -m noema.tui`), and Prometheus `/metrics`.
  - Pure JDK 17 zero-dependency Java JDBC Sidecar (`sidecars/java-jdbc`) for Oracle, Dameng, Kingbase, Hive, and Doris.
- **Documentation & Community Release Readiness**:
  - Bilingual `README.md` / `README.zh-CN.md` with demo screenshots, architecture diagram, and objective benchmark comparison.
  - `CONTRIBUTING.md`, `SECURITY.md`, sandbox deployment manual (`docs/DEPLOY.md`), GitHub Issue/PR templates, CI + 65-case Harness gate, GHCR Docker workflow, and GitHub → Gitee auto-mirror workflow.

### Verified
- `pytest`: 108 passed, 2 skipped (external live PostgreSQL integration tests gated by env).
- Deterministic Agent Harness (`eval/harness.py --mode deterministic`): 65/65 passed (100.0% overall, 100.0% security redline pass rate).
- L2 Compiler & Security Benchmark (`eval/runner.py`): 50/50 passed (100.0%).
- `ruff` lint & `scripts/check_guardrails.py` (`<=300` lines/file in `src/noema/`, pure `core/`): passed.

[0.2.0]: https://github.com/startLight2019/noema/releases/tag/v0.2.0
