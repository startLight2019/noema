import type {
  BoardCardLive,
  DocCitation,
  FeedbackItem,
  ModelingDraftResult,
  PulseAlertItem,
  PulseRuleItem,
  QueryContract,
  RolePolicyItem,
  DatasourceProfileItem,
  SemanticDomainMeta,
  StudioTableMeta,
  TrustedAssetItem,
  WhyReport,
} from "./types";

let activeUserRole = "ADMIN";

export function getActiveUserRole(): string {
  return activeUserRole;
}

export function setActiveUserRole(roleId: string): void {
  activeUserRole = roleId || "ADMIN";
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  return {
    "x-user-role": activeUserRole,
    ...extra,
  };
}

export async function fetchDomainMetrics(): Promise<SemanticDomainMeta> {
  const res = await fetch("/api/v1/domain/metrics");
  if (!res.ok) throw new Error("Failed to load domain metadata");
  return res.json();
}

export async function executeContractDirect(
  contract: QueryContract,
  sessionId?: string,
): Promise<{
  compiled: {
    track: "governed" | "exploratory";
    dialect: string;
    sql: string;
    tables: string[];
    applied_row_policies: string[];
  };
  columns: string[];
  rows: Record<string, unknown>[];
  snapshot_hash: string;
}> {
  const headers = authHeaders({ "Content-Type": "application/json" });
  if (sessionId) {
    headers["x-session-id"] = sessionId;
  }
  const res = await fetch("/api/v1/query/contract", {
    method: "POST",
    headers,
    body: JSON.stringify(contract),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function streamNaturalQuery(
  sessionId: string,
  question: string,
  onEvent: (eventType: string, payload: Record<string, unknown>) => void,
): Promise<void> {
  const res = await fetch("/api/v1/query/stream", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ session_id: sessionId, question }),
  });
  if (!res.ok || !res.body) {
    throw new Error(`Query failed: HTTP ${res.status}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      const dataLine = frame
        .split("\n")
        .find((line) => line.startsWith("data: "));
      if (!dataLine) continue;
      const parsed = JSON.parse(dataLine.slice(6)) as {
        type: string;
        payload: Record<string, unknown>;
      };
      onEvent(parsed.type, parsed.payload);
    }
  }
}

export async function fetchTrustedAssets(): Promise<TrustedAssetItem[]> {
  const res = await fetch("/api/v1/trusted-assets");
  return res.ok ? res.json() : [];
}

export async function fetchSemanticYaml(): Promise<{ domain: string; yaml_text: string }> {
  const res = await fetch("/api/v1/semantic/yaml");
  if (!res.ok) throw new Error("Failed to load semantic YAML");
  return res.json();
}

export async function saveSemanticYaml(yamlText: string): Promise<{ ok: boolean; yaml_text: string }> {
  const res = await fetch("/api/v1/semantic/yaml", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml_text: yamlText }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Invalid YAML");
  return data;
}

export async function fetchFeedback(): Promise<FeedbackItem[]> {
  const res = await fetch("/api/v1/feedback");
  return res.ok ? res.json() : [];
}

export async function submitFeedback(payload: {
  session_id: string;
  question: string;
  sql: string;
  contract: QueryContract | null;
  note: string;
}): Promise<FeedbackItem> {
  const res = await fetch("/api/v1/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("Failed to submit feedback");
  return res.json();
}

export async function promoteFeedback(id: number): Promise<void> {
  const res = await fetch(`/api/v1/feedback/${id}/promote`, { method: "POST" });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "Promote failed");
  }
}

export async function dismissFeedback(id: number): Promise<void> {
  const res = await fetch(`/api/v1/feedback/${id}/dismiss`, { method: "POST" });
  if (!res.ok) throw new Error("Dismiss failed");
}

export interface ModelsState {
  mode: "llm" | "demo";
  active_model: string;
  models: string[];
  dialect?: string;
  datasource?: string;
}

export async function fetchModels(): Promise<ModelsState> {
  const res = await fetch("/api/v1/models");
  if (!res.ok) return { mode: "demo", active_model: "RuleBasedDemoLlm", models: [] };
  return res.json();
}

export async function switchActiveModel(model: string): Promise<ModelsState> {
  const res = await fetch("/api/v1/models/active", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Failed to switch model");
  return data;
}

export async function runWhyInvestigation(payload: {
  dataset: string;
  metric: string;
  base_period: { start: string; end: string };
  current_period: { start: string; end: string };
}): Promise<WhyReport> {
  const res = await fetch("/api/v1/analysis/why", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Why investigation failed");
  return data;
}

export async function searchDocs(query: string): Promise<DocCitation[]> {
  const res = await fetch(`/api/v1/docs/search?q=${encodeURIComponent(query)}`);
  return res.ok ? res.json() : [];
}

export async function fetchBoardCards(): Promise<BoardCardLive[]> {
  const res = await fetch("/api/v1/board/cards?live=true", { headers: authHeaders() });
  return res.ok ? res.json() : [];
}

export async function pinBoardCard(title: string, contract: QueryContract): Promise<void> {
  const res = await fetch("/api/v1/board/cards", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ title, contract }),
  });
  if (!res.ok) throw new Error("Pin card failed");
}

export async function deleteBoardCard(id: string): Promise<void> {
  const res = await fetch(`/api/v1/board/cards/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!res.ok) throw new Error("Delete card failed");
}

export async function fetchPulseRules(): Promise<PulseRuleItem[]> {
  const res = await fetch("/api/v1/pulse/rules");
  return res.ok ? res.json() : [];
}

export async function createPulseRule(rule: PulseRuleItem): Promise<void> {
  const res = await fetch("/api/v1/pulse/rules", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(rule),
  });
  if (!res.ok) throw new Error("Create rule failed");
}

export async function runPulseCheck(payload?: {
  webhook_url?: string;
  channel?: "generic" | "wecom" | "feishu";
}): Promise<{ alerts: PulseAlertItem[]; notified_count: number }> {
  const res = await fetch("/api/v1/pulse/run", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload ?? {}),
  });
  if (!res.ok) throw new Error("Pulse run failed");
  return res.json();
}

export async function inspectStudioDatasource(payload?: {
  url?: string;
  schema_name?: string;
}): Promise<{ dialect: string; datasource: string; tables: StudioTableMeta[] }> {
  const res = await fetch("/api/v1/studio/datasource/inspect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "探测数据源失败");
  return data;
}

export async function fetchStudioDatasources(): Promise<DatasourceProfileItem[]> {
  const res = await fetch("/api/v1/studio/datasources");
  return res.ok ? res.json() : [];
}

export async function deleteStudioDatasource(profileId: string): Promise<void> {
  const res = await fetch(`/api/v1/studio/datasources/${encodeURIComponent(profileId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "删除数据源失败");
  }
}

export async function activateStudioDatasource(payload: {
  url?: string;
  name?: string;
  profile_id?: string;
  schema_name?: string;
}): Promise<{
  ok: boolean;
  dialect: string;
  datasource: string;
  table_count: number;
  profile?: DatasourceProfileItem;
}> {
  const res = await fetch("/api/v1/studio/datasource/activate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "切换数据源失败");
  return data;
}

export async function generateModelingDraft(payload: {
  tables: string[];
  domain_name: string;
  datasource_name: string;
  raw_doc_text: string;
  doc_filename?: string;
  datasource_url?: string;
}): Promise<ModelingDraftResult> {
  const res = await fetch("/api/v1/studio/modeling/draft", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "生成语义草案失败");
  return data;
}

export async function publishModelingDraft(payload: {
  yaml_text: string;
  glossary_md: string;
}): Promise<{ ok: boolean; domain: string; yaml_text: string }> {
  const res = await fetch("/api/v1/studio/modeling/publish", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "发布失败");
  return data;
}

export async function fetchActiveGlossary(): Promise<{ domain: string; glossary_md: string }> {
  const res = await fetch("/api/v1/studio/glossary");
  if (!res.ok) throw new Error("加载业务词典失败");
  return res.json();
}

export async function fetchRoles(): Promise<RolePolicyItem[]> {
  const res = await fetch("/api/v1/policies/roles");
  return res.ok ? res.json() : [];
}

export async function saveRolePolicy(role: RolePolicyItem): Promise<RolePolicyItem> {
  const res = await fetch(`/api/v1/policies/roles/${encodeURIComponent(role.role_id)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(role),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "保存角色失败");
  return data;
}

export async function deleteRolePolicy(roleId: string): Promise<void> {
  const res = await fetch(`/api/v1/policies/roles/${encodeURIComponent(roleId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "删除角色失败");
  }
}

export async function exportResultXlsx(payload: {
  title: string;
  question: string;
  columns: string[];
  rows: Record<string, unknown>[];
  sql?: string;
  track?: string;
  snapshot_hash?: string;
}): Promise<void> {
  const res = await fetch("/api/v1/export/xlsx", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "导出 Excel 失败");
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${payload.title.slice(0, 30) || "noema_report"}.xlsx`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
