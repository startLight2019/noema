# Noema 产品化路线图

> 本文档记录从「引擎完成」走向「产品可用/企业可落地」待办项及其优先级。
> 架构与功能设计见 [DESIGN.md](DESIGN.md)，工程护栏见 [AGENTS.md](../AGENTS.md)。

## P0 — 上线前必须（已完成 ✅ / 进行中）

| 项 | 状态 | 说明 |
| --- | --- | --- |
| CI 门禁自动化 | ✅ | `.github/workflows/ci.yml`：ruff + pytest + guardrails + web build，PR/push 强制执行 |
| API 限流与配额 | ✅ | 查询入口按用户滑动窗口限流，`NOEMA_RATE_LIMIT_PER_MIN` 配置（0 关闭，默认 60/min） |
| 真实 LLM 黄金集评测 | ✅ | `eval/golden_live.yaml`（7 题结构化断言）+ `eval/harness.py --mode live-llm`，exit code 门禁 ≥ 85% |

## P1 — 企业落地必备

| 项 | 动机 | 建议切分 |
| --- | --- | --- |
| 数据解读（洞察叙述） ⭐ 智能问数对标第一优先 | 腾讯云 ChatBI / 网易有数 / 阿里 DataWorks 全部标配；当前 completed turn 的 summary 仅为模板文案 | ✅ `core/insights.py` 确定性叙述（总览/领先项/趋势）追加进 summary，`tests/test_insights.py` |
| 智能追问建议 ⭐ | WrenAI 每答必生成 3 个相关问题，对话体验标配 | ✅ `TurnResult.suggested_questions` + result_snapshot/suggestions 事件 + 前端 chips |
| 图表意图推荐与图型扩充 ⭐ | 现仅「单指标+维度→饼，其余→柱/线」；行业按问题意图选图 | ✅ `ChartView.recommendChartMode`：时间列/趋势词→折线、占比词或≤6类→饼图、漏斗/转化词→漏斗图、排名词+多行→条形图；地图图型待后续 |
| 嵌入分发能力 | SQLBot 靠「嵌入一切」（iframe/n8n/Dify）铺量决定生态位 | ✅ 受限 Embed JWT（禁探索 SQL/收敛数据集/Origin 校验）+ `routes_embed.py`（`/api/v1/embed/tokens`、`/embed.js`）+ `/embed` 精简会话页与治理台生成器 |
| 可选向量检索后端 | Spider 2.0 头号错误是 schema linking（27.6%）；单域 10 表够用、百表吃力 | ✅ `core/retrieval.py`（`TextRetriever`/`EmbeddingRetriever`/百表 `select_relevant_datasets`）+ `adapters/vector_retriever.py`（`noema.retrievers` `entry_points`：默认零依赖词法，按需挂 `openai_embedding`） |
| 数据就绪时间透出 | 竞品普遍显示「数据更新至 X 时 X 分」，可控性卖点一部分 | ✅ `GET /api/v1/datasource/freshness`：经合规网关探测各数据集物理 MAX(time)（TTL 300s 缓存，逻辑时间字段→物理列映射），`tests/test_observability_freshness.py` |
| PG 持久化后端（AuditSink / SessionStore 优先） | 审计与会话丢不起；SQLite 无法多副本部署与备份 | ✅ `pg_audit_store.py` + `pg_session_store.py` + `storage/factory.py`（SQLAlchemy 实现、预留 `workspace_id` 列与复合索引，设 `NOEMA_PG_DSN` 自动切换） |
| OIDC / OAuth2 登录集成 | `AuthProvider` 扩展点已留，企业客户第一诉求是接 SSO；同时补 JWT refresh + 密钥轮换 | ✅ `adapters/auth_oidc.py`（`noema.auth_providers` `entry_points`、JWKS 缓存/轮换、角色映射）+ `auth_jwt.py`（`fallback_secrets` 密钥轮换、`/api/v1/auth/refresh`） |
| 可观测性 | 生产排障无据可查：缺 metrics / traces / 审计外发 | ✅ Prometheus `/metrics`（零依赖自研：请求数、耗时累计、限流拒绝数），AuditSink HTTP/SIEM 转发与 LLM token 计量待后续 |
| 多租户（workspace）schema 预研 | M5 目标，需提前确认是否会推翻 session/board 表结构 | ✅ 预研定稿见 [MULTI_TENANT_RFC.md](MULTI_TENANT_RFC.md)：13 张表逐一评估、平滑加列方案与安全边界 |
| 沙箱部署手册 | 生产强制 Docker 无网只读容器，但缺准备步骤文档 | ✅ 见 [DEPLOY.md](DEPLOY.md)：沙箱镜像构建、隔离红线冒烟、Docker Compose、`/metrics` 反代隔离基线 |

## P2 — 开源增长与信任

| 项 | 说明 |
| --- | --- |
| 英文 README | 承接 Vanna 停更用户群，最小化为英文版 README + 快速开始 |
| 发布工程 | PyPI 发包、OCI 镜像发布、CHANGELOG + semver、官方镜像预编译 web/dist（免除本地 npm build） |
| 语义层编写指南 | 「3 分钟可用」承诺配套教程：YAML 字段逐一示例 + 探索 SQL 沉淀指标工作流 |
| 安全模型文档 | 威胁模型 + 双轨行列权限保证边界，这是产品核心卖点，值得单独写透 |
| HTTPS / CORS 部署基线 | 反向代理配置样例（Nginx/Caddy） |
| 评测趋势看板 | golden set + L2 结果按时间序列存档，防回退 |

## AgentScope 2.0 增量赋能路径（借力不重构）

> 架构原则：**绝不把重型 Agent 框架耦合进 `src/noema/core/`**，通过标准协议（MCP / A2A）与 `entry_points` 插件边界按需借力。

| 路径 | 状态 | 能力定位与接口边界 |
| --- | --- | --- |
| 1. MCP 能力外放（治理问数作为工具底座） | ✅ | `src/noema/mcp/server.py` + `python -m noema.mcp`（支持 `stdio` / `streamable-http` / `sse`）+ `noema-mcp` CLI：暴露 `list_metrics`、`ask_data`、`run_contract`、`explain_contract`、`investigate_why`、`search_glossary`、`get_data_freshness` 与 `noema://domain/*` Resources，直接挂载至 AgentScope 2.0 `Toolkit.register_mcp_client`（`StdIOStatefulClient` / `HttpStatelessClient`），每次调用强过 `sqlglot` AST 行列权限与 `AuditSink` |
| 2. 多智能体协同外接（上层研究编排 + Noema 事实底线） | 规划 | 由外部 AgentScope `ReActAgent` / `MsgHub` / `Pipeline` 编排周报撰稿、跨源调研与多角色审校，通过 MCP 或 A2A（`/.well-known/agent.json` + `/a2a/tasks/send`）调用 Noema 获取带 `snapshot_hash` 与 `all_claims_verified` 的可复算事实底座 |
| 3. 长期记忆与向量检索外挂（`noema.retrievers` 插件反哺） | 规划 | 基于 `TextRetriever` 与 `noema.retrievers` `entry_points`，将 AgentScope 生态的 Embedding / VectorStore / Long-Term Memory（用户偏好口径与历史纠偏）以独立插件接入 Noema 黄金示例 RAG、口径检索与百表 Schema Linking，主仓保持零额外必装重型依赖 |
| 4. 可观测性与批量评测协同（Studio / OpenTelemetry Trace & Eval） | 规划 | 将 `TraceRecorder`、`AuditSink` 与 `eval/harness.py` 通过可选插件/OTel exporter 接入 AgentScope Studio 与统一评测看板，打通跨 Agent 调用链 Trace 与 Token 归因，不改变确定性内核 |

## P3 — 远期方向（有明确依据，暂不动手）

| 项 | 依据 | 风险提示 |
| --- | --- | --- |
| 预测与 What-if 情景仿真 | DataHunter/Data Neo 已将其列为对传统 ChatBI 的代差能力 | 幻觉准确性风险高，与「复算可信」人设有张力，需确定性预测算子先行 |
| 查询缓存 / 预计算 | 多用户高频重跑与活看板钉卡重算的性能底座 | 先做结果级缓存，勿过早引入物化视图复杂度 |
| 跨数据集治理问数 | Track A 目前单 dataset 契约，跨域只能走探索轨道 | 需先设计跨域契约校验，避免绕过行列权限 |
| 自建黄金集规模化（点踩转化） | SQLBot「越问越准」路径：点踩校准队列题目回流黄金集 | 是低风险持续动作，随版本迭代滚动进行 |

> 2026-12 智能问数竞品调研（WrenAI / DB-GPT / SQLBot / Snowflake Cortex Analyst / Databricks Genie / ThoughtSpot Spotter / 腾讯云 ChatBI / 网易有数 / 阿里 DataWorks）的两个核心结论，指导上表排序：
> 1. 语义层带来 17-25 个百分点准确率提升（dbt / Cube / Snowflake 第一方测试一致）——Noema 方向正确，重点应放在体验补齐而非架构重构；
> 2. 带 ⭐ 的三项（数据解读、追问建议、图表意图推荐）全是「确定性算子 + 模板」实现，与 Noema 反幻觉哲学同构，投入产出比最高。

## 约定

- 任何新改动仍受 `scripts/check_guardrails.py` 三道门禁约束（pytest / ruff / guardrails）。
- 每完成一项，在此表中标 ✅ 并附实现入口（文件/命令）。
