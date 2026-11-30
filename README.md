# Noema（格物问数）

> **Noema** (*Νόημα*) — 被意向性精准锚定的清晰意义对象。
> 轻量、协议干净（Apache-2.0）、契约优先（Contract-first）的 Python 企业级智能问数与分析内核。

## 核心定位

- **双轨查询引擎**：
  - **Track A（治理轨道）**：已建模业务域走 `QueryContract`（Pydantic 强校验）→ `sqlglot` AST 确定性编译与行列权限注入，指标口径零漂移。
  - **Track B（探索逃生舱）**：未建模临时探索走受控 SQL AST 只读校验 + 白名单校验 + 强制外包行权限子查询，结果显式标注 `[治理口径]` 或 `[探索 SQL]`，并支持按角色/域关闭。
- **MySQL & PostgreSQL 优先打通**：通过 `sqlglot` AST 统一多方言转译与安全重写，提供自动 Schema 探测（Profiler）与双向 YAML 语义维护。
- **优雅交互控制台（Web + MCP + AG-UI）**：支持可编辑查询胶囊（Query Pills 免 LLM 毫秒重跑）、`@` 指标联想、`⌘K` 认证资产面板、右侧证据抽屉、点踩校准队列与标准 MCP Server。
- **全链路治理与复算**：列隐藏/脱敏、SHA-256 快照指纹、确定性内置分析算子、分级 Docker Python 沙箱与 `claims` 断言复算门禁。

## 快速开始

### 1. 一键本地启动（零配置 Demo 模式）

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run python -m noema.server
```

启动后访问 [http://127.0.0.1:8088/](http://127.0.0.1:8088/) 即可体验。默认自动初始化合成销售域 SQLite 演示库与零配置演示规划器；配置 `.env` 中的 `NOEMA_DATASOURCE_URL` 与 `NOEMA_LLM_*` 后即可直连 MySQL / PostgreSQL 与任意 OpenAI 兼容大模型（DeepSeek / Qwen / GLM / Ollama 等）。

### 2. Docker Compose 一键部署

```bash
docker compose up -d --build
```

### 3. 运行测试、L2 50 题基准评测与架构护栏

```bash
uv run pytest -v
uv run python eval/runner.py
uv run ruff check src tests scripts eval
uv run python scripts/check_guardrails.py
```

详细产品与架构设计见 [docs/DESIGN.md](docs/DESIGN.md)，工程护栏见 [AGENTS.md](AGENTS.md)。

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。
