# Noema（格物问数）

> **Noema** (*Νόημα*) — 被意向性精准锚定的清晰意义对象。
> 轻量、协议干净（Apache-2.0）、契约优先（Contract-first）的 Python 企业级智能问数与主动分析平台。

## 核心能力全景（v1.0 – v2.0）

- **双轨安全查询引擎**：
  - **Track A（治理轨道）**：已建模业务域走 `QueryContract`（Pydantic 强校验）→ `sqlglot` AST 确定性编译与行列权限注入，指标口径零漂移。
  - **Track B（探索逃生舱）**：未建模临时探索走 AST 只读校验 + 白名单校验 + 强制外包行权限子查询，显式标注 `[治理口径]` / `[探索 SQL]`。
- **MySQL / PostgreSQL & 企业异构数据源**：原生支持 MySQL / PG 自动探测与实库执行，并提供纯 JDK 17 零依赖 **Java JDBC Sidecar**（[sidecars/java-jdbc](sidecars/java-jdbc/README.md)）对接 Oracle / 达梦 / 人大金仓 / Hive / Doris。
- **多步 “Why” 根因调查 + 制度口径引用**：自动遍历非时间维度执行受控下钻、加法归因拆解与 `claims` 数学复算，并自动检索挂载的 Markdown 业务口径手册引用。
- **主动智能与活看板**：Bento Grid 活看板（Pin to Board 实时重算）与 **Pulse 主动异动监控**（自动归因 + 企微 / 飞书 / Webhook 推送）。
- **优雅交互与开放生态**：
  - **Web 控制台**：Query Pills（免 LLM 毫秒重跑）、`@` 指标联想、`⌘K` 认证资产面板、图表点击下钻、右侧证据抽屉、点踩校准队列与 YAML ↔ 运行时双向热更新。
  - **全协议接入**：Python SDK（`noema.sdk.NoemaClient`）、SSH/CLI 交互终端（`python -m noema.tui`）、AG-UI 流式 API、标准 **MCP Server** 与 **A2A Agent 协议**（`/.well-known/agent.json`）。

## 快速开始

### 1. 一键本地启动

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run python -m noema.server
```

浏览器打开 [http://127.0.0.1:8088/](http://127.0.0.1:8088/)（配置 `.env` 时按 `NOEMA_PORT` 访问）。未配置 `.env` 时自动启用 SQLite 合成销售演示库与零配置演示规划器；配置 `NOEMA_DATASOURCE_URL` 与 `NOEMA_LLM_*` 后立即连接真实数据库与大模型。

### 2. 终端 TUI 与 Docker Compose 部署

```bash
uv run python -m noema.tui
docker compose up -d --build
```

### 3. 测试、L2 50 题评测与架构护栏

```bash
uv run pytest -v
uv run python eval/runner.py
uv run ruff check src tests scripts eval
uv run python scripts/check_guardrails.py
```

真实 LLM 黄金集评测（需 `.env` 配置 `NOEMA_LLM_*`，7 题结构化断言 + 安全红线，退出码门禁 ≥ 85%）：

```bash
uv run python eval/harness.py --mode live-llm --models <模型名> --json-out eval/report.json
```

详细产品与架构设计见 [docs/DESIGN.md](docs/DESIGN.md)，产品化路线图见 [docs/ROADMAP.md](docs/ROADMAP.md)，工程护栏见 [AGENTS.md](AGENTS.md)。

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。
