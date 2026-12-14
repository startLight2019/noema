import { describe, expect, it } from "vitest";
import type { SemanticDomainMeta, TurnItem } from "../types";
import {
  buildDynamicStarters,
  buildMarkdownBrief,
  DEFAULT_STARTERS,
  errorBadgeText,
  filterMentionCandidates,
  formatDomainDisplay,
  upsertStep,
} from "../utils/workbench";

const customDomain: SemanticDomainMeta = {
  version: 1,
  domain: "retail_ops",
  description: "retail",
  datasets: [
    {
      name: "orders",
      table: "dws_orders",
      description: "",
      default_time_field: "dt",
      metrics: [
        { name: "net_rev", label: "净营收", expression: "SUM(net)", aliases: ["销售额"], additive: true, unit: "元" },
        { name: "order_cnt", label: "订单数", expression: "COUNT(1)", aliases: [], additive: true, unit: "单" },
      ],
      dimensions: [
        { name: "channel", column: "channel", type: "string", aliases: ["渠道"], sample_values: [] },
        { name: "city", column: "city", type: "string", aliases: ["城市"], sample_values: [] },
        { name: "dt", column: "dt", type: "date", aliases: ["日期"], sample_values: [] },
      ],
    },
  ],
};

const emptyDomain: SemanticDomainMeta = { version: 1, domain: "empty", description: "", datasets: [] };

describe("workbench utilities", () => {
  it("builds dynamic starters by workspace state", () => {
    expect(buildDynamicStarters(null, false)).toEqual([]);
    expect(buildDynamicStarters(emptyDomain, false)).toEqual([]);
    expect(buildDynamicStarters(customDomain, true)).toEqual(DEFAULT_STARTERS);

    const starters = buildDynamicStarters(customDomain, false);
    expect(starters).toEqual([
      "各渠道的净营收总览",
      "按月看净营收趋势",
      "按渠道对比净营收和订单数",
      "各城市的净营收分布",
    ]);
  });

  it("formats domain labels and error badges", () => {
    expect(
      formatDomainDisplay(customDomain, {
        workspace_mode: "demo",
        has_datasource: true,
        has_semantic_model: true,
        has_llm: false,
        domain: "sales",
        datasource: "sqlite",
        active_model: "RuleBasedDemoLlm",
        llm_mode: "demo",
      }),
    ).toBe("销售演示沙箱");
    expect(formatDomainDisplay(null, null)).toBe("加载中");
    expect(formatDomainDisplay(emptyDomain, null)).toBe("空白工作区");
    expect(formatDomainDisplay(customDomain, null)).toBe("retail_ops");

    const baseErr = {
      trace_id: "1",
      stage: "compile",
      model: "demo",
      dialect: "sqlite",
      attempts: 1,
      summary: "x",
      raw_error: "x",
      hint: "x",
      attempt_errors: [],
      timestamp: "2026-01-01",
    };
    expect(errorBadgeText({ ...baseErr, category: "permission_denied" })).toBe("权限拦截 · 诊断");
    expect(errorBadgeText({ ...baseErr, category: "validation_error" })).toBe("契约校验失败 · 诊断");
    expect(errorBadgeText(null)).toBe("执行异常 · 诊断");
  });

  it("filters @ mention candidates by label or key", () => {
    expect(filterMentionCandidates("查一下总计", customDomain)).toEqual([]);
    expect(filterMentionCandidates("按@渠道", customDomain)).toEqual([
      { key: "channel", label: "渠道", kind: "维度" },
    ]);
    expect(filterMentionCandidates("看下 @net_rev", customDomain)).toEqual([
      { key: "net_rev", label: "净营收", kind: "指标" },
    ]);
  });

  it("replaces connect placeholder and updates progress steps in place", () => {
    const t0 = upsertStep(
      [
        {
          key: "connect:1",
          step: "connect",
          label: "connecting",
          detail: "",
          status: "running",
          attempt: 1,
          durationMs: 0,
          startedAt: 100,
        },
      ],
      { step: "plan", label: "生成契约", detail: "规划中", status: "running", attempt: 1 },
    );
    expect(t0).toHaveLength(1);
    expect(t0[0].step).toBe("plan");

    const t1 = upsertStep(t0, {
      step: "compile",
      label: "SQL 编译",
      detail: "OK",
      status: "done",
      attempt: 1,
      duration_ms: 4,
    });
    const t2 = upsertStep(t1, {
      step: "plan",
      label: "生成契约",
      detail: "已完成",
      status: "done",
      attempt: 1,
      duration_ms: 12,
    });
    expect(t2.map((s) => `${s.key}:${s.status}`)).toEqual(["plan:1:done", "compile:1:done"]);
  });

  it("builds markdown brief and truncates rows over 50", () => {
    const manyRows = Array.from({ length: 65 }, (_, i) => ({ region: `R${i}`, gmv: i * 100 }));
    const turn: TurnItem = {
      id: "t1",
      question: "各大区成交额",
      loading: false,
      steps: [],
      source: "governed",
      summary: "华东领先",
      contract: null,
      compiled: {
        track: "governed",
        dialect: "sqlite",
        sql: "SELECT region, SUM(pay_amount) AS gmv FROM orders GROUP BY region",
        tables: ["orders"],
        applied_row_policies: [],
      },
      columns: ["region", "gmv"],
      rows: manyRows,
      snapshot_hash: "snap_abc",
      doc_citations: [],
      clarification: null,
      timeline: [],
      startedAt: 1000,
    };

    const md = buildMarkdownBrief("sales", [turn], "2026-12-08T00:00:00Z");
    expect(md).toContain("# Noema 问数分析简报 (sales)");
    expect(md).toContain("共 65 行，简报仅展示前 50 行");
    expect(md).toContain("| R49 | 4900 |");
    expect(md).not.toContain("| R50 | 5000 |");
    expect(md).toContain("```sql\nSELECT region");
  });
});
