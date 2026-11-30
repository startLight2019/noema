# Noema（格物问数）产品与架构总设计蓝图

## 1. 哲学立意与产品定位

**Noema**（古希腊语 *Νόημα*，现象学中“被意向性清晰锚定的意义对象”）致力于将模糊的自然语言问题，锚定为可审计、可治理、可复算的确定性数据事实。

- **开源协议**：纯 **Apache-2.0**，商用与二开友好。
- **技术栈定位**：Python 3.12 + `uv` + FastAPI + Pydantic v2 + `sqlglot` + SQLAlchemy 2.x + 标准 OpenAI Chat Completions 兼容。
- **差异化目标**：比 WrenAI 更轻（单机零外置集群可起）、比 SQLBot 更可控（双轨契约编译 + 强制 AST 行列权限 + 复算门禁）、承接 Vanna 停更后的 Python 生态位并自带完整 Web/MCP/AG-UI 交付能力。

---

## 2. 六大核心架构决策（已定稿）

1. **双轨制核心引擎**
   - **Track A（治理轨道）**：命中已建模指标域时，LLM 仅输出结构化 `QueryContract` JSON，由 `sqlglot` 确定性编译为目标方言 SQL。
   - **Track B（探索逃生舱）**：未建模临时探索走 LLM 生成 SQL → `sqlglot` AST 只读校验 + 表白名单校验 + 强制外包行权限子查询。结果显式区分标注 `[治理口径]` / `[探索 SQL]`，高敏场景可按角色/数据源一键关闭 Track B。
2. **渐进式双向语义层**
   - 连库自动探测表结构、关系与 Top-K 枚举生成草稿（3 分钟可用）；
   - 支持 Web 可视化维护（含探索 SQL 一键沉淀为标准指标/黄金示例），并与 Git YAML 双向同步。
3. **安全红线与分级分析沙箱**
   - 行级权限在 AST 层强制包裹注入，列隐藏/脱敏在返回前与落盘前执行；
   - 80% 常见分析（同环比、占比、维拆归因、XLSX 导出）走平台确定性算子；20% 开放式深度分析走 LLM 生成 Python（生产强制 Docker/Podman 无网只读容器且永不静默回退；开发态支持显式开启本地沙箱），并经断言复算（`claims`）与有界重试（最多 2 次）。
4. **自研极轻显式状态机 + 逐轮路由**
   - 独立持久化 `SessionQueryState` 承接连续追问 State Diff；
   - 遇时间或口径歧义先出结构化澄清选项，简单取数直通、复杂归因进多步规划，不绑死重型 Agent 框架。
5. **v1.0 三件套 + 优雅交互体验版图**
   - 首发三件套：极简 Web 问数/证据/语义台 + 标准 MCP Server + 对齐 AG-UI 规范的流式 API；
   - 五大优雅交互原语：可编辑查询胶囊（Query Pills，改维度/时间/筛选绕过 LLM 毫秒重跑）、`@` 语义补全与 `⌘K` 命令面板、单行克制执行轨道 + 右侧证据抽屉、原地结构化澄清卡与图表下钻、Bento Grid 活看板。
6. **开源内核与企业私有插件硬解耦**
   - `AuthProvider`、`DatasourceAdapter`、`SemanticLoader`、`AuditSink` 全部通过 Python `entry_points` 与外部目录挂载扩展；
   - 开源主仓严禁混入公司专有表结构、词表或内部认证代码；未来需要 Oracle/达梦/Hive 时可外挂轻量 Java JDBC Sidecar。

---

## 3. 总体分层架构

```mermaid
flowchart TB
  USER["业务用户 / 管理员 / 外部 Agent"] --> GW["接入层: FastAPI (AG-UI SSE) + 极简 Web 台 + MCP Server"]
  GW --> AUTH["身份层: AuthProvider 插件 (Dev / Session / OIDC / HeaderJWT)"]
  AUTH --> ORCH["编排层: 逐轮路由 + 显式 SessionQueryState 状态机 + 结构化澄清"]

  ORCH --> SEM["语义与知识层: 自动探测 + 双向 YAML 语义模型 + 黄金示例 RAG"]
  ORCH --> TRACKA["Track A 治理轨道: QueryContract (Pydantic)"]
  ORCH --> TRACKB["Track B 探索逃生舱: 受控 SQL"]

  TRACKA --> COMP["确定性编译与安全门禁 (sqlglot AST): 白名单 + 行权限注入 + 只读校验 + 方言转译"]
  TRACKB --> COMP

  COMP --> EXEC["只读执行层: MySQL / PostgreSQL 适配器 + 列脱敏 + 不可变快照 Hash"]
  EXEC --> OP["确定性内置算子 (80%): 同环比 / 占比 / 维拆归因 / XLSX"]
  EXEC --> SAND["分级 Python 沙箱 (20%): 生产强制 Docker 无网只读容器"]

  OP --> VERIFY["可信验证与审计层: Claims 复算门禁 + 有界重试 + AuditSink"]
  SAND --> VERIFY
  VERIFY --> GW
```

---

## 4. M1 → M5 演进路线图

| 阶段 | 目标版本 | 核心里程碑内容 | 关键验收指标 |
| --- | --- | --- | --- |
| **M1** | `v0.1` 确定性内核 | MySQL/PG 语义模型与 Profiler、双轨 `sqlglot` 编译器、AST 行权限包裹、列脱敏与 SHA-256 快照、确定性内置算子、插件接口 | L1 确定性安全/方言门禁 100% 通过；本机 MySQL & PG 实库联调通过 |
| **M2** | `v0.5` 智能编排引擎 | 显式追问状态机、结构化澄清、Domain Scoping、Trusted Assets 认证模板、黄金示例 RAG、Docker 沙箱与复算门禁、AG-UI SSE + MCP Server | 50 题双库 L2 基准评测准确率 ≥ 85%、越权率 0%；MCP 可直连外部客户端 |
| **M3** | **`v1.0` 开源正式版** | 极简 Web 台（Query Pills 可编辑胶囊、`@` 补全、`⌘K` 面板、右侧证据抽屉）、点踩校准队列、探索 SQL 一键沉淀、双向 YAML/UI、`docker compose` 一键体验 | 外部用户 3 分钟跑通合成 Demo；企业私有插件独立挂载通过 L3 业务评测 |
| **M4** | `v1.5` 深度归因与企业生态 | 多步“Why”根因调查 Agent、图表点击下钻、非结构化口径文档检索、可选 Java JDBC Sidecar（Oracle/达梦/Hive/Doris）、Python SDK + TUI | 复杂归因问题输出带复算证据链报告；JDBC Sidecar 打通异构数仓 |
| **M5** | `v2.0` 主动智能与开放网络 | 主动指标异动监控（Pulse）与企微/飞书/Webhook 推送、Bento 活看板、A2A 多 Agent 协作、多租户工作空间与审计报表 | 定时巡检捕获异动并推送归因简报；A2A 协议协同可用 |
