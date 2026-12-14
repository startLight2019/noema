import type { WorkspaceStatus } from "../api";
import type {
  ErrorDetail,
  ProgressStep,
  SemanticDomainMeta,
  StoredTurnItem,
  TurnItem,
} from "../types";

export const DEFAULT_STARTERS = [
  "各大区成交额",
  "按月看成交额和订单量趋势",
  "华东区各渠道成交额",
  "大客户3月和4月的客单价趋势",
];

export function storedToTurn(st: StoredTurnItem): TurnItem {
  return {
    id: `hist-${st.id}`,
    question: st.question,
    loading: false,
    steps: [],
    source: st.source,
    summary: st.summary,
    contract: st.contract,
    compiled: st.compiled,
    columns: st.columns,
    rows: st.rows,
    snapshot_hash: st.snapshot_hash,
    doc_citations: [],
    clarification: null,
    timeline: [],
    startedAt: Date.parse(st.created_at) || Date.now(),
  };
}

export function buildDynamicStarters(
  domain: SemanticDomainMeta | null,
  isDemoWorkspace: boolean,
): string[] {
  if (!domain || domain.datasets.length === 0) return [];
  if (isDemoWorkspace || domain.domain === "sales" || domain.domain === "sales_demo") {
    return DEFAULT_STARTERS;
  }
  const ds = domain.datasets[0];
  if (!ds || ds.metrics.length === 0) return [];
  const m1 = ds.metrics[0].label || ds.metrics[0].name;
  const m2 = ds.metrics[1]?.label || ds.metrics[1]?.name;
  const dims = ds.dimensions.filter((d) => d.name !== ds.default_time_field);
  const d1 = dims[0]?.aliases[0] || dims[0]?.name;
  const d2 = dims[1]?.aliases[0] || dims[1]?.name;
  const out: string[] = [];
  if (d1) out.push(`各${d1}的${m1}总览`);
  if (ds.default_time_field) out.push(`按月看${m1}趋势`);
  if (d1 && m2) out.push(`按${d1}对比${m1}和${m2}`);
  if (d2) out.push(`各${d2}的${m1}分布`);
  if (out.length === 0) out.push(`统计全量${m1}`);
  return Array.from(new Set(out)).slice(0, 4);
}

export function formatDomainDisplay(
  domain: SemanticDomainMeta | null,
  workspaceStatus: WorkspaceStatus | null,
): string {
  if (workspaceStatus?.workspace_mode === "demo") return "销售演示沙箱";
  if (!domain) return "加载中";
  if (domain.datasets.length === 0) return "空白工作区";
  if (domain.domain === "sales" || domain.domain === "sales_demo") return "销售演示沙箱";
  return domain.domain;
}

export function errorBadgeText(err?: ErrorDetail | null): string {
  if (!err) return "执行异常 · 诊断";
  if (err.category === "permission_denied") return "权限拦截 · 诊断";
  if (err.category === "network_error") return "网关连接异常 · 诊断";
  if (err.category === "llm_http_error") return "模型接口异常 · 诊断";
  if (err.category === "db_error") return "数据库异常 · 诊断";
  if (err.category === "validation_error") return "契约校验失败 · 诊断";
  return "执行异常 · 诊断";
}

export function connectStep(): ProgressStep {
  return {
    key: "connect:1",
    step: "connect",
    label: "已连接事件流，正在准备…",
    detail: "",
    status: "running",
    attempt: 1,
    durationMs: 0,
    startedAt: Date.now(),
  };
}

export function localStep(
  label: string,
  detail: string,
  durationMs: number,
  status: ProgressStep["status"] = "done",
): ProgressStep {
  return {
    key: `local:${label}`,
    step: "local",
    label,
    detail,
    status,
    attempt: 1,
    durationMs,
    startedAt: Date.now() - durationMs,
  };
}

export function upsertStep(
  timeline: ProgressStep[],
  payload: Record<string, unknown>,
): ProgressStep[] {
  const step = String(payload.step || "");
  const attempt = Number(payload.attempt ?? 1);
  const key = `${step}:${attempt}`;
  const base = timeline.filter((s) => s.step !== "connect");
  const idx = base.findIndex((s) => s.key === key);
  const next: ProgressStep = {
    key,
    step,
    label: String(payload.label || step),
    detail: String(payload.detail || ""),
    status: (payload.status as ProgressStep["status"]) || "done",
    attempt,
    durationMs: Number(payload.duration_ms ?? 0),
    startedAt: idx >= 0 ? base[idx].startedAt : Date.now(),
  };
  if (idx >= 0) {
    const copy = base.slice();
    copy[idx] = next;
    return copy;
  }
  return [...base, next];
}

export function settleTurn(t: TurnItem, failed = false): TurnItem {
  const timeline = failed
    ? t.timeline.map((s) => (s.status === "running" ? { ...s, status: "error" as const } : s))
    : t.timeline;
  return { ...t, timeline, loading: false, totalMs: Date.now() - t.startedAt };
}

export function filterMentionCandidates(
  input: string,
  domain: SemanticDomainMeta | null,
): Array<{ key: string; label: string; kind: string }> {
  const atIndex = input.lastIndexOf("@");
  if (atIndex === -1 || !domain) return [];
  const filter = input.slice(atIndex + 1).trim().toLowerCase();
  const ds = domain.datasets[0];
  if (!ds) return [];
  const all = [
    ...ds.metrics.map((m) => ({ key: m.name, label: m.label, kind: "指标" })),
    ...ds.dimensions.map((d) => ({ key: d.name, label: d.aliases[0] || d.name, kind: "维度" })),
  ];
  return all.filter(
    (item) =>
      !filter ||
      item.label.toLowerCase().includes(filter) ||
      item.key.toLowerCase().includes(filter),
  );
}

export function buildMarkdownBrief(
  domainName: string,
  turns: TurnItem[],
  exportedAt = new Date().toISOString(),
): string {
  const sections = turns
    .filter((t) => !t.loading && t.columns.length > 0)
    .map((t, idx) => {
      const hdr = `| ${t.columns.join(" | ")} |`;
      const sep = `| ${t.columns.map(() => "---").join(" | ")} |`;
      const body = t.rows
        .slice(0, 50)
        .map((r) => `| ${t.columns.map((c) => String(r[c] ?? "")).join(" | ")} |`)
        .join("\n");
      const truncNote =
        t.rows.length > 50
          ? `\n\n> 注：共 ${t.rows.length} 行，简报仅展示前 50 行，完整数据请导出 Excel。`
          : "";
      const sqlBlock = t.compiled?.sql ? `\n\`\`\`sql\n${t.compiled.sql}\n\`\`\`\n` : "";
      return `## ${idx + 1}. ${t.question}\n\n- 口径轨道：${t.source}\n- 摘要：${t.summary || "-"}\n- 快照 Hash：\`${t.snapshot_hash || "-"}\`\n\n${hdr}\n${sep}\n${body}${truncNote}\n${sqlBlock}`;
    });
  return `# Noema 问数分析简报 (${domainName || "report"})\n\n导出时间：${exportedAt}\n\n${sections.join("\n---\n\n")}`;
}
