<div align="center">

# Noema

**Contract-first, governed enterprise Data Agent & ChatBI engine**

[English](README.md) · [简体中文](README.zh-CN.md) · [Architecture](docs/DESIGN.md) · [Deployment](docs/DEPLOY.md) · [Roadmap](docs/ROADMAP.md)

[![CI](https://github.com/startLight2019/noema/actions/workflows/ci.yml/badge.svg)](https://github.com/startLight2019/noema/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/startLight2019/noema/actions/workflows/docker.yml/badge.svg)](https://github.com/startLight2019/noema/actions/workflows/docker.yml)
[![License](https://img.shields.io/badge/License-Apache--2.0-2c5e4f.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776ab.svg)](pyproject.toml)
[![MCP Ready](https://img.shields.io/badge/MCP-Stdio%20%7C%20HTTP-c44d2d.svg)](src/noema/mcp/server.py)
[![Harness](https://img.shields.io/badge/Agent%20Harness-65%2F65%20Passed-2c5e4f.svg)](eval/harness.py)

</div>

---

> **Noema** (*Νόημα*) — an object of thought made clear and anchored by intent.
> An Apache-2.0, lightweight, **Contract-first** Python engine built so LLMs never improvise unaudited SQL against your production tables.

---

## Visual Tour

<p align="center">
  <img src="docs/assets/hero-light.png" alt="Noema Split Ask Workbench (Light)" width="100%" />
  <br />
  <sub><b>Modern Split Ask Workbench (Light)</b> — Decluttered top bar, collapsible session + quick-term left rail, and paper-inspired posture canvas</sub>
</p>

| Query Pills + Split Evidence Inspector | Visual Bento Live Board |
| :---: | :---: |
| ![Noema Query Pills and Split Evidence Inspector](docs/assets/ask-chart-pills.png) | ![Noema Visual Bento Live Board](docs/assets/bento-board.png) |
| **Multi-Step Why Attribution + Divergence Bars** | **RBAC / RLS / Column Masking Console (Dark)** |
| ![Noema Why Attribution](docs/assets/why-attribution.png) | ![Noema RBAC Policy Console](docs/assets/admin-dark.png) |

---

## Why Noema? (Dual-Track Deterministic Core)

Most ChatBI / Text-to-SQL projects feed table schemas directly to an LLM and execute whatever SQL comes back. When metric definitions change, filters get dropped, or permissions rely on system prompts, hallucinations turn into financial and security incidents.

Noema separates **intent understanding** (LLM or deterministic planner) from **query compilation & security enforcement** ([`src/noema/core/`](src/noema/core/) has zero LLM or Web framework dependencies):

```mermaid
flowchart LR
    U["User / MCP Client / A2A Agent"] --> O["Agent & Semantic Layer"]
    O -->|"Modeled Metric & Dim (Track A)"| C["QueryContract (Pydantic)"]
    O -->|"Unmodeled Ad-hoc (Track B)"| E["Read-Only AST Escape Hatch"]
    C --> G["sqlglot AST Compiler + RLS & Column Masking"]
    E --> G
    G --> DB["SQLite / MySQL / PostgreSQL / Java JDBC Sidecar"]
    DB --> V["Claims Math Verifier + Insights"]
    V --> OUT["Web Workbench / Embed / Bento & Pulse"]
```

- **Track A (Governed Orbit)**: Modeled domains validate a structured `QueryContract` via Pydantic, deterministically compile SQL through `sqlglot` AST transforms, and inject row-level security (`WHERE`) and column masking (`hide` / `mask_phone` / `hash`).
- **Track B (Controlled Exploratory Orbit)**: Explicitly disabled for unprivileged roles; requires `sqlglot` AST single-statement read-only verification, table allowlisting, forced subquery RLS wrapping, and clamped `LIMIT`.
- **Zero-LLM Re-execution (Query Pills & Drill-Down)**: Adjusting dimensions, metrics, time grain, filters, or clicking chart bars re-runs deterministically via the compiler in milliseconds.

---

## How Noema Compares

Every architecture trades off flexibility, footprint, and governance depth. Here is how Noema compares objectively against four common approaches:

| Capability | **Noema (v0.2)** | RAG Text-to-SQL SDKs (e.g., Vanna.ai) | Semantic-First Stacks (e.g., WrenAI) | Heavyweight BI / Multi-Agent Platforms (e.g., DB-GPT, SuperSonic) | Closed SaaS ChatBI (Tableau Pulse / Genie / Quick BI) |
| --- | --- | --- | --- | --- | --- |
| **Primary Architecture** | Contract-first Python engine (`QueryContract` + `sqlglot` AST) | Prompt/RAG SQL generation library | Multi-service semantic MDL + UI | Full platform / multi-component suite | Vendor-hosted proprietary BI |
| **Core Kernel Isolation** | Pure `noema.core` (0 LLM/Web imports, 65-case offline harness) | Coupled to LLM & vector runner | Service-oriented MDL engine | Heavy runtime dependencies | Closed vendor backend |
| **Row / Column Security** | Deterministic AST RLS injection + result column masking | DIY by caller | Access control at workspace/view level | Platform RBAC integration | Mature enterprise vendor IAM |
| **Attribution & Proof** | Multi-step Why decomposition + additive claims verification + glossary quotes | Manual / custom code | Text explanation + SQL | Partial anomaly / chart summary | Strong proprietary insights (e.g., Pulse) |
| **Zero-Dep Local Boot** | Single process (`uv run python -m noema.server` + embedded SQLite demo) | Python script quickstart | Multi-container Docker Compose | Multi-container / Java + Python | SaaS signup / license required |
| **Heterogeneous / China DBs** | Built-in MySQL/PG + optional zero-dep JDK 17 JDBC Sidecar | Via Python DB drivers | Connector plugins | Connector plugins | Commercial connectors |
| **Open Agent Protocols** | Native MCP Server (`stdio` / HTTP) + A2A + Restricted Embed JWT | Python API | API / MCP | SDK / API | Vendor API / proprietary embeds |

### Scope & Honest Non-Goals
- **What Noema is**: A lightweight, auditable governed BI question-answering, attribution, and proactive alerting engine you can self-host or embed inside your own agent workflows.
- **What Noema is not**: A pixel-perfect spreadsheet report designer or complex multi-tab dashboard studio; also, full multi-tenant workspace isolation is currently documented in RFC ([`docs/MULTI_TENANT_RFC.md`](docs/MULTI_TENANT_RFC.md)) rather than enforced across multi-tenant API routes today.

---

## Key Capabilities

- **Dual-Track Security Engine**: `QueryContract` Pydantic contracts (Track A) + fail-closed `sqlglot` AST exploratory guardrails (Track B) + uploaded document HTML/prompt-injection sanitizer (`docs/extract` & Modeling Studio).
- **Why Root-Cause Engine & Claims Verification**: Iterates non-time dimensions, computes additive contribution deltas (`ΣΔ`) with deterministic conservation checks, and retrieves Markdown business glossary citations.
- **Bento Live Board & Pulse Alerting**: Pin live governed cards (`Pin to Board`) and configure periodic anomaly checks pushing to WeCom, Feishu, or generic Webhooks.
- **Visual Governance Workbench**:
  - **Data Studio**: MySQL/PG table introspection, zero-FK relation discovery with sample-overlap validation, AI semantic draft generation, YAML ↔ runtime hot updates, and one-click version rollback.
  - **RBAC, OIDC & Embed Distribution**: Custom role RLS/column masking policies, JWKS-verified OIDC (`entry_points`) + JWT key rotation, and restricted Embed JWT (`/embed`, `/embed.js`) for CRM/portal/Dify embedding.
- **Production Storage & Observability**: Zero-config SQLite by default; switches seamlessly to PostgreSQL (`NOEMA_PG_DSN`) for `AuditSink` & `SessionStore`, plus Prometheus `/metrics`, `/api/v1/datasource/freshness`, and Excel/Markdown export.
- **Open Ecosystem**: Python SDK (`noema.sdk.NoemaClient`), interactive TUI (`python -m noema.tui`), AG-UI SSE streaming, A2A agent card (`/.well-known/agent.json`), optional vector retriever plugins (`noema.retrievers`), and a native **MCP Server** (`noema-mcp`).

---

## Quick Start

### Option 1: 10-Second Zero-Config Docker

By default, Noema boots into a **clean empty workspace** with zero fake data pollution, ready for your own database & OpenAI-compatible LLM (plus a one-click **Demo Sandbox** toggle in the UI). Pass `-e NOEMA_MODE=demo` to launch directly into the isolated sales demo sandbox:

```bash
# Clean workspace (default) — connect your DB or toggle Demo Sandbox in UI
docker run -d --name noema -p 8088:8088 ghcr.io/startlight2019/noema:latest

# Direct isolated sales demo sandbox (sales_order) with zero external dependencies
docker run -d --name noema-demo -p 8088:8088 -e NOEMA_MODE=demo ghcr.io/startlight2019/noema:latest
```

Open [http://127.0.0.1:8088/](http://127.0.0.1:8088/). Pass `-e NOEMA_DATASOURCE_URL=...` and `-e NOEMA_LLM_API_KEY=...` (or mount `.env`) to connect your own database and OpenAI-compatible LLM.

> Inside the container `localhost` is the container itself. When adding a datasource for a database on your host, use `host.docker.internal` as the host (and allow connections from the host network).

### Option 2: Run From Source (`uv` + Node.js)

```bash
git clone https://github.com/startLight2019/noema.git
cd noema
uv sync
cd web && npm install && npm run build && cd ..
uv run python -m noema.server
```

Copy [`.env.example`](.env.example) to `.env` when ready to configure PostgreSQL persistence, JWT/OIDC auth, rate limiting, or real data warehouses. For Docker Compose (including the optional Java 17 JDBC Sidecar for Oracle / Dameng / Kingbase / Doris), see [`docker-compose.yml`](docker-compose.yml) and [`docs/DEPLOY.md`](docs/DEPLOY.md).

### Option 3: Mount as an MCP Server or CLI TUI

Expose Noema's governed metrics (`list_metrics`, `ask_data`, `run_contract`, `explain_contract`, `investigate_why`, `search_glossary`, `get_data_freshness`) over `stdio` or `streamable-http`:

```json
{
  "mcpServers": {
    "noema": {
      "command": "uv",
      "args": ["--directory", "/path/to/noema", "run", "noema-mcp"]
    }
  }
}
```

Or explore from the terminal TUI:

```bash
uv run python -m noema.tui
```

---

## Benchmarks & Quality Gates

All guardrails and deterministic benchmarks run offline without network access:

```bash
uv run pytest -v                                   # 108 passed, 2 skipped (external PG integration gated by env)
uv run python eval/harness.py --mode deterministic # 65/65 passed (overall=100.0%, security=100.0%)
uv run python eval/runner.py                       # 50/50 L2 compiler & security benchmark passed
uv run ruff check src tests scripts eval
uv run python scripts/check_guardrails.py          # Verifies <= 300 lines/file under src/noema/ and core/ purity
```

To evaluate your live LLM against the 7-case golden redline suite (requires `NOEMA_LLM_*` in `.env`, fails below 85%):

```bash
uv run python eval/harness.py --mode live-llm --models <model-name> --json-out eval/report.json
```

---

## Documentation & Community

- Architecture & Core Principles: [`docs/DESIGN.md`](docs/DESIGN.md)
- Production & Sandbox Deployment: [`docs/DEPLOY.md`](docs/DEPLOY.md)
- Product Roadmap & AgentScope 2.0 Integration: [`docs/ROADMAP.md`](docs/ROADMAP.md)
- Multi-Tenant Workspace Design RFC: [`docs/MULTI_TENANT_RFC.md`](docs/MULTI_TENANT_RFC.md)
- Engineering Guardrails for Contributors & Agents: [`AGENTS.md`](AGENTS.md)
- Contributing Guide: [`CONTRIBUTING.md`](CONTRIBUTING.md)
- Security Policy: [`SECURITY.md`](SECURITY.md)
- Changelog: [`CHANGELOG.md`](CHANGELOG.md)

Primary repository: [GitHub (`startLight2019/noema`)](https://github.com/startLight2019/noema) · China mirror: [Gitee (`startlight123/noema`)](https://gitee.com/startlight123/noema).  
Licensed under the [Apache License 2.0](LICENSE).
