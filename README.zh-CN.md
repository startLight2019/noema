<div align="center">

# Noema（格物问数）

**契约优先、治理驱动的轻量企业级智能问数与主动分析引擎**

[English](README.md) · [简体中文](README.zh-CN.md) · [架构设计](docs/DESIGN.md) · [生产部署](docs/DEPLOY.md) · [产品路线图](docs/ROADMAP.md)

[![CI](https://github.com/startLight2019/noema/actions/workflows/ci.yml/badge.svg)](https://github.com/startLight2019/noema/actions/workflows/ci.yml)
[![Docker Publish](https://github.com/startLight2019/noema/actions/workflows/docker.yml/badge.svg)](https://github.com/startLight2019/noema/actions/workflows/docker.yml)
[![License](https://img.shields.io/badge/License-Apache--2.0-2c5e4f.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776ab.svg)](pyproject.toml)
[![MCP Ready](https://img.shields.io/badge/MCP-Stdio%20%7C%20HTTP-c44d2d.svg)](src/noema/mcp/server.py)
[![Harness](https://img.shields.io/badge/Agent%20Harness-65%2F65%20Passed-2c5e4f.svg)](eval/harness.py)

</div>

---

> **Noema**（*Νόημα*）—— 被意向性精准锚定的清晰意义对象。
> 基于 Apache-2.0 协议的轻量 Python 智能问数平台：让大模型负责语义理解与协作，把口径编译、行列权限与安全红线彻底交给确定性内核。

---

## 界面一览

<p align="center">
  <img src="docs/assets/hero-light.png" alt="Noema 左右分栏宣纸问数工作台（亮色）" width="100%" />
  <br />
  <sub><b>现代左右分栏问数工作台（亮色）</b> — 收敛顶栏环境菜单 + 可折叠历史/治理指标速查侧栏 + 语义态势条</sub>
</p>

| 三栏问数台 · 查询胶囊与右侧分栏证据 | 可视化 Bento 网格活看板 |
| :---: | :---: |
| ![Noema 三栏问数台与右侧证据](docs/assets/ask-chart-pills.png) | ![Noema Bento 活看板](docs/assets/bento-board.png) |
| **多步 “Why” 根因双向贡献条与复算校验** | **四层权限中心 · RLS 行过滤与列脱敏（暗色）** |
| ![Noema Why 根因分析](docs/assets/why-attribution.png) | ![Noema 权限中心](docs/assets/admin-dark.png) |

---

## 为什么做 Noema？（双轨确定性内核）

大多数 Text-to-SQL / ChatBI 工具把表结构直接喂给大模型拼接 SQL 并执行——一旦遇到复杂比率口径、漏加过滤条件或依赖 Prompt 约定权限，就会直接演变为指标漂移甚至数据泄露事故。

Noema 严格隔离 **语义规划层** 与 **确定性内核层**（[`src/noema/core/`](src/noema/core/) 零 LLM SDK、零 Web 框架耦合）：

```mermaid
flowchart LR
    U["业务用户 / MCP 客户端 / A2A 智能体"] --> O["语义规划与检索层"]
    O -->|"已建模口径 (Track A)"| C["QueryContract (Pydantic 契约)"]
    O -->|"未建模临时探索 (Track B)"| E["AST 只读逃生舱"]
    C --> G["sqlglot AST 编译器 + RLS 行权限 & 列脱敏"]
    E --> G
    G --> DB["SQLite / MySQL / PostgreSQL / Java JDBC Sidecar"]
    DB --> V["Claims 数学复算校验 + 确定性洞察"]
    V --> OUT["Web 工作台 / 嵌入视图 / Bento 活看板 & Pulse"]
```

- **Track A（治理轨道）**：已建模业务域必须通过 Pydantic `QueryContract` 强契约校验，经 `sqlglot` AST 确定性生成目标方言 SQL 并强制注入行过滤条件（`WHERE`）与列级脱敏策略（`hide` / `mask_phone` / `hash`）。
- **Track B（可控探索逃生舱）**：非管理员视角默认关闭；开启时也强制经过 `sqlglot` AST 单语句只读校验、授权表白名单校验、基础表外包 RLS 子查询包裹与 `LIMIT` 钳制，并在界面显式标识口径来源。
- **0 LLM 耗时交互闭环**：调整查询胶囊（指标 / 维度 / 时间粒度 / 筛选条件）或点击图表柱子下钻，直接编译重算，毫秒级响应。

---

## 与主流同类项目的客观对比

不同技术路线在部署体积、安全确定性与 BI 覆盖面上各有取舍，下表按真实架构特征整理客观对比：

| 对比维度 | **Noema (v0.2)** | 轻量 Text-to-SQL 库（如 Vanna.ai） | 语义层优先框架（如 WrenAI） | 重型多组件 ChatBI（如 DB-GPT / SuperSonic） | 闭源商业智能（Tableau Pulse / Databricks Genie / 阿里云小 Q） |
| --- | --- | --- | --- | --- | --- |
| **核心路线** | 契约优先 Python 引擎（`QueryContract` + `sqlglot` AST） | RAG 检索 + Prompt 生成 SQL SDK | 多服务 MDL 语义层 + UI | 全栈多组件生态平台 | 厂商闭源 SaaS / 企业套件 |
| **内核可测试性** | `noema.core` 零外部框架耦合，内置 65 题无网 Harness | 耦合向量库与 LLM 调用链 | 依赖整套服务端运行 | 组件较多、依赖链路长 | 闭源不可定制内部逻辑 |
| **行列权限与脱敏** | AST 级行过滤注入 + 查询结果列掩码/隐藏 | 需业务方自行二次封装 | 工作区 / 视图级权限控制 | 依赖平台级统一权限体系 | 商业级 IAM 体系完备 |
| **归因与防幻觉** | 多步 Why 归因拆解 + 加法守恒复算 + 说明书出处引用 | 需自行编排上层代码 | SQL 解释 + 指标语义校验 | 偏重图表生成与局部总结 | 商业级主动洞察体验成熟 |
| **零依赖本地启动** | 单进程即启（`uv run python -m noema.server` + 内置 SQLite 演示库） | 脚本级快速验证 | 多容器 Docker Compose | 多容器部署（Python/Java 混合） | 需采购 / 开通云服务 |
| **国产信创扩展** | 原生 MySQL/PG + 纯 JDK 17 零依赖 JDBC Sidecar | 依赖对应 Python 驱动 | 连接器插件 | 连接器插件 | 商业适配驱动 |
| **开放 Agent 协议** | 原生 MCP Server（`stdio`/HTTP）+ A2A + 受限 Embed JWT | Python 函数调用为主 | HTTP API / MCP | SDK / API | 厂商专有 API 与商业嵌入 |

### 能力边界与非目标（坦诚说明）
- **定位聚焦**：Noema 专注做“可信治理问数、确定性归因与主动异动告警”轻量引擎，与上层应用（门户、IM 机器人、Agent 编排平台）无缝结合。
- **明确不替代**：不追求成为像素级复杂报表设计器或类 Excel 电子表格 BI；多租户完整隔离目前处于 RFC 设计阶段（详见 [`docs/MULTI_TENANT_RFC.md`](docs/MULTI_TENANT_RFC.md)），当前单实例面向单一受控工作空间。

---

## 核心特性

- **双轨安全内核与文档防注入**：`QueryContract`（Track A）+ `sqlglot` AST 逃生舱（Track B）+ 上传 `.docx`/`.md` 口径文档 HTML 剥离与提示词注入拦截。
- **多步 “Why” 根因调查**：自动遍历非时间维度下钻归因、校核 `ΣΔ` 加法守恒（`all_claims_verified`），并关联展示 Markdown 制度手册原文。
- **Bento 活看板与 Pulse 异动巡检**：一键固定实时卡片（受当前角色行权限约束），支持后台定时巡检与企业微信 / 飞书 / Webhook 告警推送。
- **一站式数据治理工作台**：
  - **数据接入与智能建模**：MySQL / PostgreSQL 自动探测、无物理外键跨表关联实证探测、YAML ↔ 运行时双向热发布与历史版本一键回滚。
  - **权限、OIDC 与嵌入分发**：可视化配置行权限与列脱敏、支持 JWKS 校验的 OIDC 登录插件（`entry_points`）、JWT 密钥轮换及受限 Embed JWT（`/embed`、`/embed.js`）。
- **生产持久化与可观测性**：默认 SQLite 开箱即用；配置 `NOEMA_PG_DSN` 自动切换 PostgreSQL 持久化审计与会话；内置 Prometheus `/metrics` 与数据集物理鲜度探测（`/api/v1/datasource/freshness`）。
- **全协议生态对接**：Python SDK（`noema.sdk.NoemaClient`）、终端 TUI（`python -m noema.tui`）、AG-UI SSE 流式接口、标准 **MCP Server**（`noema-mcp`）、A2A 协议（`/.well-known/agent.json`）及可选向量检索插件（`noema.retrievers`）。

---

## 快速开始

### 方式一：一条 Docker 命令 10 秒体验

Noema 默认以**干净空白工作台**启动（零假数据污染，直接引导接入你的数据库与大模型），同时在首页支持**一键启用隔离演示沙箱**。如需启动即直入内置销售演示沙箱，可传入 `-e NOEMA_MODE=demo`：

```bash
# 默认干净工作台（无假数据，界面支持一键启用/退出演示沙箱）
docker run -d --name noema -p 8088:8088 ghcr.io/startlight2019/noema:latest

# 启动即直入零配置内置销售演示沙箱（sales_order）
docker run -d --name noema-demo -p 8088:8088 -e NOEMA_MODE=demo ghcr.io/startlight2019/noema:latest
```

浏览器打开 [http://127.0.0.1:8088/](http://127.0.0.1:8088/) 即可进入引导工作台或体验内置销售演示沙箱；传入 `-e NOEMA_DATASOURCE_URL=...` 与 `-e NOEMA_LLM_API_KEY=...` 即可连入真实数据库与 OpenAI 兼容大模型。

> 在治理台「数据接入」里连接宿主机数据库时，主机地址要填 `host.docker.internal`（容器内的 `localhost` 指向容器自身），并确保数据库允许来自宿主网络的连接。

### 方式二：从源码本地启动（`uv` + Node.js）

```bash
git clone https://github.com/startLight2019/noema.git
cd noema
uv sync
cd web && npm install && npm run build && cd ..
uv run python -m noema.server
```

生产环境或 Docker Compose 部署（含可选 Java 17 JDBC Sidecar 对接 Oracle / 达梦 / 人大金仓 / Doris）请参考 [`.env.example`](.env.example)、[`docker-compose.yml`](docker-compose.yml) 与 [`docs/DEPLOY.md`](docs/DEPLOY.md)。

### 方式三：作为 MCP Server 或 CLI TUI 接入外部 Agent

支持 `stdio`、`streamable-http` 与 `sse` 传输，向 Claude Desktop / Cursor / AgentScope 暴露 `list_metrics`、`ask_data`、`run_contract`、`explain_contract`、`investigate_why`、`search_glossary` 与 `get_data_freshness`：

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

或直接启动交互式终端 TUI：

```bash
uv run python -m noema.tui
```

---

## 评测与工程门禁

所有测试、护栏与确定性回归均支持离线快速运行：

```bash
uv run pytest -v                                   # 108 passed, 2 skipped（外部 PG 集成用例按环境变量门控）
uv run python eval/harness.py --mode deterministic # 65/65 全部通过（安全红线 100.0%）
uv run python eval/runner.py                       # 50/50 L2 契约编译与安全基准全部通过
uv run ruff check src tests scripts eval
uv run python scripts/check_guardrails.py          # 校验 src/noema/ 单文件 <= 300 行及 core/ 零外部耦合
```

真实大模型 7 题黄金集红线评测（需在 `.env` 配置 `NOEMA_LLM_*`，通过率低于 85% 失败退出）：

```bash
uv run python eval/harness.py --mode live-llm --models <模型名> --json-out eval/report.json
```

---

## 文档与仓库镜像

- 产品架构与核心原则：[`docs/DESIGN.md`](docs/DESIGN.md)
- 生产沙箱部署手册：[`docs/DEPLOY.md`](docs/DEPLOY.md)
- 路线图与 AgentScope 2.0 协同路径：[`docs/ROADMAP.md`](docs/ROADMAP.md)
- 多租户演进设计 RFC：[`docs/MULTI_TENANT_RFC.md`](docs/MULTI_TENANT_RFC.md)
- 工程护栏红线：[`AGENTS.md`](AGENTS.md)
- 贡献指南：[`CONTRIBUTING.md`](CONTRIBUTING.md) · 安全漏洞上报：[`SECURITY.md`](SECURITY.md) · 更新日志：[`CHANGELOG.md`](CHANGELOG.md)

GitHub 主仓（Issue / PR / Release 主阵地）：[`https://github.com/startLight2019/noema`](https://github.com/startLight2019/noema)  
Gitee 国内镜像（自动单向同步 `main` 与标签）：[`https://gitee.com/startlight123/noema`](https://gitee.com/startlight123/noema)  
基于 [Apache License 2.0](LICENSE) 开源。
