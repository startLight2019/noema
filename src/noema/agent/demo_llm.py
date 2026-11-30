"""Zero-config rule-based demo planner used when NOEMA_LLM_API_KEY is unset."""

from __future__ import annotations

import json
import re
from typing import Any

from noema.agent.llm import LlmClient


class RuleBasedDemoLlm(LlmClient):
    """Deterministic local planner allowing out-of-the-box demos without an LLM API key."""

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        del system_prompt
        payload = json.loads(user_prompt)
        question = str(payload.get("question", "")).strip()
        domain = payload.get("domain") or {}
        datasets = domain.get("datasets") or []
        dataset_name = datasets[0]["name"] if datasets else "sales_order"
        state = payload.get("session_state") or {}
        last_contract = state.get("last_contract")

        clarified = any(
            marker in question
            for marker in ("3000", "渠道=大客户", "渠道 = 大客户")
        )
        if "大客户" in question and not clarified:
            return {
                "action": "clarify",
                "clarification": {
                    "question": "请确认“大客户”的具体业务口径：",
                    "reason": "销售域中“大客户”既可能指销售渠道分类，也可能指高客单价订单。",
                    "options": [
                        {
                            "id": "vip_channel",
                            "label": "销售渠道 = 大客户（渠道维度口径）",
                            "description": "按 sales_channel = '大客户' 统计",
                        },
                        {
                            "id": "vip_amount",
                            "label": "单笔订单金额 >= 3000 元",
                            "description": "按大额订单金额阈值统计",
                        },
                    ],
                },
            }

        if "探索" in question or "raw sql" in question.lower():
            table_name = datasets[0]["table"] if datasets else "dws_sales_order"
            return {
                "action": "exploratory",
                "sql": (
                    f"SELECT region_name, sales_channel, SUM(pay_amount) AS gmv "
                    f"FROM {table_name} GROUP BY region_name, sales_channel ORDER BY gmv DESC"
                ),
                "explanation": "已通过 Track B 受控探索 SQL 校验并注入行级权限执行。",
            }

        if last_contract and self._is_followup(question):
            return self._build_patch(question)

        return self._build_initial_query(question, dataset_name)

    @staticmethod
    def _is_followup(question: str) -> bool:
        followup_markers = (
            "换成", "改按", "改为", "只看", "仅看", "去掉", "前", "按月", "按日", "呢",
        )
        return any(m in question for m in followup_markers)

    @staticmethod
    def _build_patch(question: str) -> dict[str, Any]:
        patch: dict[str, Any] = {}
        if "渠道" in question:
            patch["dimensions"] = ["channel"]
        elif "大区" in question or "区域" in question:
            patch["dimensions"] = ["region"]

        if "按月" in question or "月度" in question or "趋势" in question:
            patch["dimensions"] = ["order_date"]
            patch["time_grain"] = "month"

        for region in ("华东", "华北", "华南", "西南"):
            if region in question:
                patch["add_filters"] = [{"field": "region", "op": "eq", "value": region}]
                break

        if "去掉" in question or "全部" in question:
            patch["remove_filter_fields"] = ["region", "channel"]

        limit_match = re.search(r"前\s*(\d+)", question)
        if limit_match:
            patch["limit"] = int(limit_match.group(1))

        return {
            "action": "patch",
            "patch": patch,
            "explanation": "已基于上一轮查询契约进行确定性增量更新（State Diff）。",
        }

    @staticmethod
    def _build_initial_query(question: str, dataset_name: str) -> dict[str, Any]:
        metrics: list[str] = []
        if any(k in question for k in ("成交额", "销售额", "金额", "gmv", "GMV")):
            metrics.append("gmv")
        if any(k in question for k in ("订单", "单量", "多少单")):
            metrics.append("order_cnt")
        if "客单价" in question:
            metrics.append("avg_order_value")
        if not metrics:
            metrics = ["gmv", "order_cnt"]

        dimensions: list[str] = []
        time_grain: str | None = None
        if any(k in question for k in ("大区", "区域", "地区")):
            dimensions.append("region")
        if "渠道" in question:
            dimensions.append("channel")
        if any(k in question for k in ("趋势", "按月", "每月", "月度")):
            dimensions.append("order_date")
            time_grain = "month"
        if not dimensions:
            dimensions = ["region"]

        filters: list[dict[str, Any]] = []
        for region in ("华东", "华北", "华南", "西南"):
            if region in question:
                filters.append({"field": "region", "op": "eq", "value": region})
        if "渠道=大客户" in question or "销售渠道 = 大客户" in question:
            filters.append({"field": "channel", "op": "eq", "value": "大客户"})
        elif "线上" in question:
            filters.append({"field": "channel", "op": "eq", "value": "线上"})
        elif "线下" in question:
            filters.append({"field": "channel", "op": "eq", "value": "线下"})

        limit = 500
        limit_match = re.search(r"前\s*(\d+)", question)
        if limit_match:
            limit = int(limit_match.group(1))

        return {
            "action": "query",
            "contract": {
                "dataset": dataset_name,
                "metrics": metrics,
                "dimensions": dimensions,
                "time_grain": time_grain,
                "filters": filters,
                "order_by": [{"field": metrics[0], "direction": "desc"}],
                "limit": limit,
            },
            "explanation": "已按治理语义模型编译并执行（零配置演示规划器）。",
        }
