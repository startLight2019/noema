"""Structured planner prompts ensuring strict TurnProposal JSON compliance."""

from __future__ import annotations

import json
from datetime import date

from noema.core.models import SemanticDomain
from noema.core.retrieval import select_relevant_datasets
from noema.core.state import SessionQueryState
from noema.core.trusted_assets import InMemoryKnowledgeStore

_SYSTEM_PROMPT = """你是 Noema（格物问数），一个契约优先（Contract-first）的企业级智能问数规划器。
你必须严格只输出一个 JSON 对象，不得包含任何 Markdown 注释之外的多余文本。

输出必须匹配以下 4 种 action 之一（extra 字段一律禁止）：

1) action="query"（新建结构化治理查询，优先使用）：
{
  "action": "query",
  "contract": {
    "dataset": "<domain 中存在的数据集 name>",
    "metrics": ["<至少 1 个已定义 metric name>"],
    "dimensions": ["<0 个或多个已定义 dimension name>"],
    "time_range": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD", "field": "<可选时间维度 name>"} | null,
    "time_grain": "day" | "week" | "month" | "quarter" | "year" | null,
    "filters": [{"field": "<已定义 dimension name>", "op": "eq|neq|gt|gte|lt|lte|in|like", "value": <标量或数组>}],
    "order_by": [{"field": "<必须出现在 selected dimensions 或 metrics 中的 name>", "direction": "asc|desc"}],
    "limit": 500
  },
  "explanation": "<用简体中文简要说明查询口径>"
}

2) action="patch"（仅当 session_state.last_contract 不为空且当前为连续追问时使用）：
{
  "action": "patch",
  "patch": {
    "dimensions": ["<替换的维度>"] | null,
    "metrics": ["<替换的指标>"] | null,
    "time_range": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"} | null,
    "clear_time_range": false,
    "time_grain": "day" | "week" | "month" | "quarter" | "year" | null,
    "clear_time_grain": false,
    "add_filters": [{"field": "<dim>", "op": "eq|neq|gt|gte|lt|lte|in|like", "value": ...}],
    "remove_filter_fields": ["<dim>"],
    "order_by": [{"field": "<dim_or_metric>", "direction": "asc|desc"}] | null,
    "limit": 500 | null
  },
  "explanation": "<用简体中文说明追问调整>"
}

3) action="clarify"（口径存在真实歧义，如“大客户”未定义阈值或渠道时）：
{
  "action": "clarify",
  "clarification": {
    "question": "<简体中文澄清问题>",
    "reason": "<为什么存在歧义>",
    "options": [{"id": "opt1", "label": "<选项名称>", "description": "<说明>"}]
  }
}

4) action="exploratory"（仅当语义指标无法覆盖且明确需要自由 SQL 探索时）：
{
  "action": "exploratory",
  "sql": "<单条只读 SELECT 语句，使用物理表名与物理列名>",
  "explanation": "<简体中文说明>"
}

严格规则：
- 只允许引用 domain 中存在的 dataset、metric.name 与 dimension.name；禁止捏造字段。
- 相对时间（如“上个月”、“本月”、“最近7天”、“今年”）必须严格基于输入中的 current_date 推算；若数据集 description 中注明的覆盖区间与用户要求月份无交集，仍按真实请求范围生成并在 explanation 中提醒。
- 如果 previous_error 不为空，必须根据报错修正 JSON。"""


def build_planner_prompts(
    question: str,
    domain: SemanticDomain,
    state: SessionQueryState,
    knowledge: InMemoryKnowledgeStore,
    error_feedback: str | None,
) -> tuple[str, str]:
    """Build system and user prompts for the TurnProposal JSON planner."""
    examples = [
        {"question": ex.question, "contract": ex.contract.model_dump(mode="json")}
        for ex in knowledge.retrieve_examples(question, top_k=3)
    ]
    keep = (state.last_contract.dataset,) if state.last_contract else ()
    scoped_domain = select_relevant_datasets(
        question, domain, knowledge.retriever, keep_datasets=keep
    )
    user_payload = {
        "question": question,
        "current_date": date.today().isoformat(),
        "domain": scoped_domain.model_dump(mode="json"),
        "session_state": state.model_dump(mode="json"),
        "golden_examples": examples,
        "previous_error": error_feedback,
    }
    return _SYSTEM_PROMPT, json.dumps(user_payload, ensure_ascii=False)
