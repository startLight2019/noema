# 多租户（Workspace）Schema 预研与设计评审

> 状态：设计预研定稿（M5 前置评审，当前阶段不动代码）  
> 目标：在进入 M5 多租户开发前，评估引入 `workspace_id` 是否会推翻现有持久化表结构，明确平滑迁移方案与安全边界。

---

## 1. 结论先行

**不会推翻现有核心表结构，可通过「增量加列 + 复合主键/索引演进」平滑升级。**

- 现有 13 张持久化表全部采用扁平结构（无复杂跨表外键约束），新增 `workspace_id TEXT NOT NULL DEFAULT 'default'` 即可零破坏兼容单租户历史数据。
- **真正需要调整主键的只有 4 张单键配置表**（`semantic_overrides`、`glossary_overrides`、`auth_roles`、`llm_profiles` / `datasource_profiles`），它们目前用逻辑名（如 `domain`、`role_name`）直接作主键，多租户化需改为 `(workspace_id, <key>)` 复合主键。
- **核心引擎 `src/noema/core/` 无需感知租户表结构**：租户隔离仅在接入层（身份解析 `workspace_id`）和适配层（Storage / SemanticLoader / Runtime 缓存键）完成，继续保持确定性内核纯洁性。

---

## 2. 现有 13 张表逐一影响评估

| 存储模块 | 表名 | 当前主键 | 改造方式 | 是否推翻结构 | 备注 |
| --- | --- | --- | --- | --- | --- |
| `session_store` | `chat_sessions` | `id` (UUID/业务 ID) | 加 `workspace_id` + 索引 `(workspace_id, is_pinned, updated_at)` | 否 | 需在所有按 `id` 读写处加 `AND workspace_id = ?` 防水平越权 |
| `session_store` | `chat_turns` | `id` (自增) | 加 `workspace_id` + 索引 `(workspace_id, session_id, id)` | 否 | 冗余 `workspace_id` 便于按租户归档与清理 |
| `audit_store` | `audit_events` | `id` (自增) | 加 `workspace_id` + 索引 `(workspace_id, id DESC)` | 否 | 审计查询强制绑定调用方 `workspace_id`（平台超管可跨租户） |
| `board_store` | `board_cards` | `id` | 加 `workspace_id` + 索引 `(workspace_id, created_at)` | 否 | 看板钉卡按工作空间隔离 |
| `board_store` | `pulse_rules` | `id` | 加 `workspace_id` | 否 | 定时巡检 `PulseScheduler` 按 `(workspace_id, rule)` 分别加载对应租户的语义域与数据源 |
| `board_store` | `pulse_alerts` | `id` (自增) | 加 `workspace_id` + 索引 `(workspace_id, id DESC)` | 否 | 告警推送渠道（企微/飞书 Webhook）归属对应工作空间 |
| `sqlite_store` | `feedback_queue` | `id` (自增) | 加 `workspace_id` | 否 | 点踩校准队列严格按租户隔离 |
| `sqlite_store` | `promoted_examples` | `id` (自增) | 加 `workspace_id` | 否 | 黄金示例严禁跨租户污染 RAG 检索 |
| `sqlite_store` | `semantic_overrides` | `domain` | **复合主键** `(workspace_id, domain)` | **需重建主键** | 同名语义域（如 `sales`）在不同工作空间互相独立 |
| `sqlite_store` | `glossary_overrides` | `domain` | **复合主键** `(workspace_id, domain)` | **需重建主键** | 同上，口径词典按工作空间独立 |
| `sqlite_store` | `semantic_versions` | `id` (自增) | 加 `workspace_id` + 索引 `(workspace_id, domain, id DESC)` | 否 | 版本回滚校验 `workspace_id` |
| `datasource_store` | `datasource_profiles` | `id` | 加 `workspace_id` + 索引 `(workspace_id, is_active)` | 否 | 每个工作空间各自维护 `is_active` 激活数据源 |
| `llm_store` | `llm_profiles` | `id` | 加 `workspace_id` + 索引 `(workspace_id, is_active)` | 否 | 支持「平台共享模型 + 工作空间私有覆盖」两级回退 |
| `auth_store` | `auth_roles` | `name` / `id` | **复合唯一键** `(workspace_id, name)` | **需调整唯一约束** | 不同工作空间允许定义同名角色及独立行级策略 |

---

## 3. 核心架构边界与安全红线

### 3.1 `UserContext` 扩展（最小改动）

在 `src/noema/core/models.py` 的 `UserContext` 增加：

```python
workspace_id: str = "default"
```

- 默认值 `"default"` 保证所有现有单测、CLI、TUI、单租户部署零改动兼容。
- 身份层（JWT / OIDC / Embed Token）将 `workspace_id` 写入已签名的 Claims；**绝不信任客户端随意传入的 `X-Workspace-Id` Header**，除非经 `AuthProvider` 校验当前用户确属该工作空间成员。

### 3.2 Workspace 隔离与行级权限（RLS）的职责分工

- **Workspace 隔离** = 租户级物理/逻辑边界：隔离语义域 YAML、数据源连接池、会话历史、黄金示例、活看板、审计日志。
- **RLS 行权限** = 同一工作空间内的业务数据细分（如华东区销售经理只能查 `region = '华东'`）。
- 两者正交：先按 `workspace_id` 路由到对应 `WorkspaceRuntime`（独立的 `SemanticDomain` + `DatasourceAdapter` + `KnowledgeStore`），再在该工作空间内由 `sqlglot` 编译器执行既有的 RLS 强制外包。

### 3.3 运行时资源隔离（防内存泄漏）

当前 `NoemaRuntime` 为单实例单例。M5 引入多租户后：
- 改为 `WorkspaceRuntimeManager`（LRU 缓存，例如上限 `NOEMA_MAX_ACTIVE_WORKSPACES=32`），按 `workspace_id` 懒加载并管理数据源连接池生命周期。
- 限流器 `SlidingWindowRateLimiter` 的 key 从 `user_id` 升级为 `f"{workspace_id}:{user_id}"`，并支持工作空间级总配额。

---

## 4. 零停机迁移路径（M5 实施步骤）

1. **Phase 1（PG 迁移脚本前置）**：为 PostgreSQL 后端引入 Alembic 或幂等 SQL 迁移脚本；新增 `workspaces(id, name, status, created_at)` 元表，先给所有表加 `workspace_id TEXT NOT NULL DEFAULT 'default'`。
2. **Phase 2（Store 接口改造）**：为 7 个 Store 的读写方法统一增加 `workspace_id: str = "default"` 参数，并在 `test_tenant_isolation.py` 强制覆盖跨租户读写零泄漏用例。
3. **Phase 3（Runtime 与认证切换）**：启用 `WorkspaceRuntimeManager`、`AuthProvider` 签发 `workspace_id`、前端顶部增加工作空间切换器。
4. **Phase 4（收紧约束）**：将 `semantic_overrides` / `glossary_overrides` / `auth_roles` 切换为 `(workspace_id, key)` 复合主键，下线隐式 `"default"` 回退。

---

## 5. 结论对当前 P1 开发的指导约束

从现在开始，所有新建持久化表（如本次 P1 落地的 PostgreSQL 版 `AuditStore` / `SessionStore`）：
- **在建表 SQL 中提前预留 `workspace_id TEXT NOT NULL DEFAULT 'default'` 列及对应索引**，避免 M5 阶段再对生产大表执行 `ALTER TABLE` 锁表迁移。
