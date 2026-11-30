# Noema（格物问数）

> **Noema** (*Νόημα*) — 被意向性精准锚定的清晰意义对象。
> 轻量、协议干净（Apache-2.0）、契约优先（Contract-first）的 Python 企业级智能问数与分析内核。

## 核心定位

- **双轨查询引擎**：
  - **Track A（治理轨道）**：已建模业务域走 `QueryContract`（Pydantic 强校验）→ `sqlglot` AST 确定性编译与行列权限注入，指标口径零漂移。
  - **Track B（探索逃生舱）**：未建模临时探索走受控 SQL AST 只读校验 + 白名单校验 + 强制外包行权限子查询，结果显式标注 `[治理口径]` 或 `[探索 SQL]`，并支持按角色/域关闭。
- **MySQL & PostgreSQL 优先打通**：通过 `sqlglot` AST 统一多方言转译与安全重写。
- **全链路治理与复算**：列隐藏/脱敏、规范化 SHA-256 快照指纹、确定性内置分析算子 + 分级 Docker Python 沙箱。
- **开放可扩展**：原生插件化接口（`AuthProvider`、`DatasourceAdapter`、`SemanticLoader`、`AuditSink`），开源主仓与企业私有扩展硬解耦。

## 快速验证（M1 确定性内核）

使用 `uv` 管理虚拟环境与依赖：

```bash
uv sync
uv run pytest -v
uv run ruff check src tests scripts
uv run python scripts/check_guardrails.py
```

详细产品与架构设计见 [docs/DESIGN.md](docs/DESIGN.md)，工程护栏见 [AGENTS.md](AGENTS.md)。

## 许可证

Apache License 2.0，详见 [LICENSE](LICENSE)。
