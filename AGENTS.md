# Noema 工程护栏与 Vibe Coding 规范

本仓库旨在通过清晰边界保证 AI 辅助研发长期可控，不膨胀为不可维护的巨石代码。所有变更必须遵守以下红线：

1. **单文件行数上限（≤ 300 行）**
   - `src/noema/` 下任何 `.py` 文件不得超过 300 行（以 `scripts/check_guardrails.py` 校验为准）。
   - 超限必须按职责拆分模块，严禁提高阈值或静默绕过。

2. **确定性内核绝对纯洁（`src/noema/core/` 零外部耦合）**
   - `src/noema/core/` 内严禁直接或间接引入 LLM SDK（如 `openai`、`anthropic`）、Web 框架（如 `fastapi`、`uvicorn`）或 `noema.agent`。
   - 内核逻辑必须完全确定性、可无网独立单测。

3. **SQL 安全唯一入口**
   - 禁止在内核或业务层用字符串拼接/正则校验组装可执行 SQL。
   - 任何发往业务数据源的查询，都必须通过 `src/noema/core/compiler.py` 完成契约校验或 `sqlglot` AST 只读校验、表白名单校验与行级权限注入。

4. **开源安全与评测门禁**
   - 严禁向本仓库提交任何公司专有表结构、业务词表、内网地址、明文密钥或个人隐私信息。
   - 每次改动提交前必须完整通过：
     - `uv run pytest -v`
     - `uv run ruff check src tests scripts`
     - `uv run python scripts/check_guardrails.py`
