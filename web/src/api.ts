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
  SessionSummaryItem,
  StoredTurnItem,
  PulseSchedulerStatus,
  SemanticVersionItem,
  AuditEventItem,
  HarnessReport,
  TraceRecordItem,
  SemanticDomainMeta,
  StudioTableMeta,
  TrustedAssetItem,
  WhyReport,
} from "./types";

const ACCESS_TOKEN_KEY = "noema_access_token";
const REFRESH_TOKEN_KEY = "noema_refresh_token";

let activeUserRole = "ADMIN";
let activeBearerToken = "";
let inflightRefresh: Promise<string | null> | null = null;

function readSessionStorage(key: string): string {
  try {
    if (typeof sessionStorage !== "undefined") {
      return (sessionStorage.getItem(key) || "").trim();
    }
  } catch {
    // Ignore storage quota or SSR access errors
  }
  return "";
}

function writeSessionStorage(key: string, value: string): void {
  try {
    if (typeof sessionStorage !== "undefined") {
      if (value) {
        sessionStorage.setItem(key, value);
      } else {
        sessionStorage.removeItem(key);
      }
    }
  } catch {
    // Ignore storage access errors
  }
}

export function getActiveUserRole(): string {
  return activeUserRole;
}

export function setActiveUserRole(roleId: string): void {
  activeUserRole = roleId || "ADMIN";
}

export function getAuthToken(): string {
  return activeBearerToken || readSessionStorage(ACCESS_TOKEN_KEY);
}

export function setAuthToken(token: string): void {
  activeBearerToken = token.trim();
}

export function getAccessToken(): string {
  return readSessionStorage(ACCESS_TOKEN_KEY);
}

export function getRefreshToken(): string {
  return readSessionStorage(REFRESH_TOKEN_KEY);
}

export function setAuthTokens(accessToken: string, refreshToken?: string): void {
  writeSessionStorage(ACCESS_TOKEN_KEY, accessToken.trim());
  if (refreshToken !== undefined) {
    writeSessionStorage(REFRESH_TOKEN_KEY, refreshToken.trim());
  }
}

export function clearAuthTokens(): void {
  activeBearerToken = "";
  writeSessionStorage(ACCESS_TOKEN_KEY, "");
  writeSessionStorage(REFRESH_TOKEN_KEY, "");
}

function mergeAuthHeaders(extra?: HeadersInit): Record<string, string> {
  const out: Record<string, string> = {};
  if (extra) {
    if (extra instanceof Headers) {
      extra.forEach((v, k) => {
        out[k] = v;
      });
    } else if (Array.isArray(extra)) {
      for (const [k, v] of extra) out[k] = v;
    } else {
      Object.assign(out, extra);
    }
  }
  const token = activeBearerToken || getAccessToken();
  if (token) {
    out.Authorization = `Bearer ${token}`;
  } else if (!out["x-user-role"] && !out["X-User-Role"]) {
    out["x-user-role"] = activeUserRole;
  }
  return out;
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  return mergeAuthHeaders(extra);
}

function isTokenAuthError(status: number, detail: string): boolean {
  if (status === 401) return true;
  if (status !== 403) return false;
  if (/ADMIN|嵌入令牌|权限|datasets/i.test(detail)) return false;
  return /Token|Bearer|OIDC|认证|过期|签名|密钥|格式/i.test(detail) || detail === "";
}

function emitAuthExpired(): void {
  clearAuthTokens();
  if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
    window.dispatchEvent(new CustomEvent("noema:auth-expired"));
  }
}

export async function refreshAccessToken(): Promise<string | null> {
  const refresh = getRefreshToken();
  if (!refresh) return null;
  if (inflightRefresh) return inflightRefresh;
  inflightRefresh = (async () => {
    try {
      const res = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refresh }),
      });
      if (!res.ok) return null;
      const data = (await res.json().catch(() => null)) as
        | { access_token?: string; token?: string }
        | null;
      const next = (data?.access_token || data?.token || "").trim();
      if (!next) return null;
      setAuthTokens(next);
      return next;
    } catch {
      return null;
    } finally {
      inflightRefresh = null;
    }
  })();
  return inflightRefresh;
}

export async function apiFetch(
  input: string,
  init: RequestInit = {},
  retried = false,
): Promise<Response> {
  const headers = mergeAuthHeaders(init.headers);
  const res = await fetch(input, { ...init, headers });
  if (res.status !== 401 && res.status !== 403) {
    return res;
  }
  let detail = "";
  try {
    const body = (await res.clone().json()) as { detail?: unknown };
    if (typeof body?.detail === "string") detail = body.detail;
  } catch {
    detail = "";
  }
  if (!isTokenAuthError(res.status, detail) || activeBearerToken) {
    return res;
  }
  if (!retried && getRefreshToken()) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      return apiFetch(input, init, true);
    }
  }
  if (getAccessToken() || getRefreshToken() || res.status === 401 || detail) {
    emitAuthExpired();
  }
  return res;
}

export interface HealthStatus {
  status: string;
  domain: string;
  llm_mode: "llm" | "demo";
  active_model: string;
  dialect: string;
  datasource: string;
  auth_mode: "dev" | "jwt" | "oidc";
  workspace_mode: "clean" | "demo";
}

export interface AuthUserInfo {
  user_id: string;
  roles: string[];
  allowed_datasets: string[] | null;
  allow_exploratory_sql: boolean;
  auth_mode: "dev" | "jwt" | "oidc";
}

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await fetch("/health");
  if (!res.ok) throw new Error("Failed to check server health");
  return res.json();
}

export async function fetchAuthMe(): Promise<AuthUserInfo> {
  const res = await apiFetch("/api/v1/auth/me");
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "认证校验失败");
  return data;
}

export async function fetchDomainMetrics(): Promise<SemanticDomainMeta> {
  const res = await apiFetch("/api/v1/domain/metrics");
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
  const res = await apiFetch("/api/v1/query/contract", {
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

export interface DatasourceFreshnessItem {
  dataset: string;
  table: string;
  latest_ts: string | null;
  time_field?: string;
}

export async function fetchDatasourceFreshness(): Promise<DatasourceFreshnessItem[]> {
  const res = await apiFetch("/api/v1/datasource/freshness", { headers: authHeaders() });
  return res.ok ? res.json() : [];
}

export async function streamNaturalQuery(
  sessionId: string,
  question: string,
  onEvent: (eventType: string, payload: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await apiFetch("/api/v1/query/stream", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ session_id: sessionId, question }),
    signal,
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
  const res = await apiFetch("/api/v1/trusted-assets");
  return res.ok ? res.json() : [];
}

export async function fetchSemanticYaml(): Promise<{ domain: string; yaml_text: string }> {
  const res = await apiFetch("/api/v1/semantic/yaml");
  if (!res.ok) throw new Error("Failed to load semantic YAML");
  return res.json();
}

export async function saveSemanticYaml(yamlText: string): Promise<{ ok: boolean; yaml_text: string }> {
  const res = await apiFetch("/api/v1/semantic/yaml", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml_text: yamlText }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Invalid YAML");
  return data;
}

export async function fetchFeedback(): Promise<FeedbackItem[]> {
  const res = await apiFetch("/api/v1/feedback");
  return res.ok ? res.json() : [];
}

export async function submitFeedback(payload: {
  session_id: string;
  question: string;
  sql: string;
  contract: QueryContract | null;
  note: string;
}): Promise<FeedbackItem> {
  const res = await apiFetch("/api/v1/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("Failed to submit feedback");
  return res.json();
}

export async function promoteFeedback(id: number): Promise<void> {
  const res = await apiFetch(`/api/v1/feedback/${id}/promote`, { method: "POST" });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "Promote failed");
  }
}

export async function dismissFeedback(id: number): Promise<void> {
  const res = await apiFetch(`/api/v1/feedback/${id}/dismiss`, { method: "POST" });
  if (!res.ok) throw new Error("Dismiss failed");
}

export interface ModelsState {
  mode: "llm" | "demo";
  active_model: string;
  models: string[];
  dialect?: string;
  datasource?: string;
  auth_mode?: "dev" | "jwt";
}

export async function fetchModels(): Promise<ModelsState> {
  const res = await apiFetch("/api/v1/models");
  if (!res.ok) return { mode: "demo", active_model: "RuleBasedDemoLlm", models: [] };
  return res.json();
}

export async function switchActiveModel(model: string): Promise<ModelsState> {
  const res = await apiFetch("/api/v1/models/active", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Failed to switch model");
  return data;
}

export interface LlmConfigItem {
  id: string;
  name: string;
  model: string;
  base_url: string;
  source: "env" | "ui";
  readonly: boolean;
  overridden_by_env: boolean;
  is_active: boolean;
  updated_at: string;
}

export interface LlmConfigsResponse {
  mode: "llm" | "demo";
  active_model: string;
  models: string[];
  configs: LlmConfigItem[];
}

export async function fetchLlmConfigs(): Promise<LlmConfigsResponse> {
  const res = await apiFetch("/api/v1/models/configs");
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "获取模型配置失败");
  return data;
}

export async function saveLlmConfig(payload: {
  name?: string;
  base_url: string;
  api_key: string;
  model: string;
  activate?: boolean;
  test_connection?: boolean;
}): Promise<LlmConfigsResponse & { ok: boolean; overridden_by_env: boolean }> {
  const res = await apiFetch("/api/v1/models/configs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "保存模型配置失败");
  return data;
}

export async function deleteLlmConfig(profileId: string): Promise<LlmConfigsResponse> {
  const res = await apiFetch(`/api/v1/models/configs/${encodeURIComponent(profileId)}`, {
    method: "DELETE",
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "删除模型配置失败");
  return data;
}

export async function runWhyInvestigation(payload: {
  dataset: string;
  metric: string;
  base_period: { start: string; end: string };
  current_period: { start: string; end: string };
}): Promise<WhyReport> {
  const res = await apiFetch("/api/v1/analysis/why", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Why investigation failed");
  return data;
}

export async function searchDocs(query: string): Promise<DocCitation[]> {
  const res = await apiFetch(`/api/v1/docs/search?q=${encodeURIComponent(query)}`);
  return res.ok ? res.json() : [];
}

export async function fetchBoardCards(): Promise<BoardCardLive[]> {
  const res = await apiFetch("/api/v1/board/cards?live=true", { headers: authHeaders() });
  return res.ok ? res.json() : [];
}

export async function pinBoardCard(title: string, contract: QueryContract): Promise<void> {
  const res = await apiFetch("/api/v1/board/cards", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ title, contract }),
  });
  if (!res.ok) throw new Error("Pin card failed");
}

export async function deleteBoardCard(id: string): Promise<void> {
  const res = await apiFetch(`/api/v1/board/cards/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!res.ok) throw new Error("Delete card failed");
}

export async function fetchPulseRules(): Promise<PulseRuleItem[]> {
  const res = await apiFetch("/api/v1/pulse/rules");
  return res.ok ? res.json() : [];
}

export async function createPulseRule(rule: PulseRuleItem): Promise<void> {
  const res = await apiFetch("/api/v1/pulse/rules", {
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
  const res = await apiFetch("/api/v1/pulse/run", {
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
  const res = await apiFetch("/api/v1/studio/datasource/inspect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "探测数据源失败");
  return data;
}

export async function fetchStudioDatasources(): Promise<DatasourceProfileItem[]> {
  const res = await apiFetch("/api/v1/studio/datasources");
  return res.ok ? res.json() : [];
}

export async function deleteStudioDatasource(profileId: string): Promise<void> {
  const res = await apiFetch(`/api/v1/studio/datasources/${encodeURIComponent(profileId)}`, {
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
  const res = await apiFetch("/api/v1/studio/datasource/activate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "切换数据源失败");
  return data;
}

export interface DiscoveredRelationItem {
  source_table: string;
  source_column: string;
  target_table: string;
  target_column: string;
  join_type: "LEFT" | "INNER";
  confidence: number;
  evidence_type: "physical_fk" | "shared_key" | "naming_convention" | "llm_semantic";
  overlap_ratio?: number | null;
  reason: string;
}

export interface RelationAnalyzeResult {
  analyzed_table_count: number;
  used_llm: boolean;
  duration_ms?: number;
  summary: string;
  relations: DiscoveredRelationItem[];
}

export async function analyzeStudioRelations(payload: {
  tables?: string[];
  datasource_url?: string;
  verify_overlap?: boolean;
}): Promise<RelationAnalyzeResult> {
  const res = await apiFetch("/api/v1/studio/relations/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "表关联分析失败");
  return data;
}

export async function generateModelingDraft(payload: {
  tables: string[];
  domain_name: string;
  datasource_name: string;
  raw_doc_text: string;
  doc_filename?: string;
  datasource_url?: string;
  confirmed_relations?: DiscoveredRelationItem[];
}): Promise<ModelingDraftResult> {
  const res = await apiFetch("/api/v1/studio/modeling/draft", {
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
  datasource_url?: string;
  datasource_name?: string;
}): Promise<{ ok: boolean; domain: string; yaml_text: string; datasource?: string }> {
  const res = await apiFetch("/api/v1/studio/modeling/publish", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "发布失败");
  return data;
}

export async function fetchActiveGlossary(): Promise<{ domain: string; glossary_md: string }> {
  const res = await apiFetch("/api/v1/studio/glossary");
  if (!res.ok) throw new Error("加载业务词典失败");
  return res.json();
}

export async function fetchRoles(): Promise<RolePolicyItem[]> {
  const res = await apiFetch("/api/v1/policies/roles");
  return res.ok ? res.json() : [];
}

export async function saveRolePolicy(role: RolePolicyItem): Promise<RolePolicyItem> {
  const res = await apiFetch(`/api/v1/policies/roles/${encodeURIComponent(role.role_id)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(role),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "保存角色失败");
  return data;
}

export async function deleteRolePolicy(roleId: string): Promise<void> {
  const res = await apiFetch(`/api/v1/policies/roles/${encodeURIComponent(roleId)}`, {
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
  const res = await apiFetch("/api/v1/export/xlsx", {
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

export async function fetchSessions(): Promise<SessionSummaryItem[]> {
  const res = await apiFetch("/api/v1/sessions");
  return res.ok ? res.json() : [];
}

export async function fetchSessionDetail(sessionId: string): Promise<{
  session: SessionSummaryItem;
  turns: StoredTurnItem[];
}> {
  const res = await apiFetch(`/api/v1/sessions/${encodeURIComponent(sessionId)}`);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "加载会话详情失败");
  return data;
}

export async function updateSessionMeta(
  sessionId: string,
  payload: { title?: string; is_pinned?: boolean },
): Promise<SessionSummaryItem> {
  const res = await apiFetch(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "更新会话失败");
  return data;
}

export async function deleteSessionRecord(sessionId: string): Promise<void> {
  const res = await apiFetch(`/api/v1/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error("删除会话失败");
}

export async function deletePulseRule(ruleId: string): Promise<void> {
  const res = await apiFetch(`/api/v1/pulse/rules/${encodeURIComponent(ruleId)}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error("删除监控规则失败");
}

export async function fetchPulseAlerts(limit = 20): Promise<PulseAlertItem[]> {
  const res = await apiFetch(`/api/v1/pulse/alerts?limit=${limit}`);
  return res.ok ? res.json() : [];
}

export async function fetchPulseScheduler(): Promise<PulseSchedulerStatus> {
  const res = await apiFetch("/api/v1/pulse/scheduler");
  if (!res.ok) {
    return {
      enabled: false,
      interval_seconds: 300,
      channel: "generic",
      webhook_configured: false,
      last_run_at: null,
      last_error: null,
    };
  }
  return res.json();
}

export async function configurePulseScheduler(payload: {
  enabled: boolean;
  interval_seconds: number;
  webhook_url?: string;
  channel?: "generic" | "wecom" | "feishu";
}): Promise<PulseSchedulerStatus> {
  const res = await apiFetch("/api/v1/pulse/scheduler", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "更新调度配置失败");
  return data;
}

export async function extractDocText(payload: {
  filename: string;
  content_base64: string;
}): Promise<{ text: string; blocked_patterns: string[]; warnings: string[] }> {
  const res = await apiFetch("/api/v1/docs/extract", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "文档解析失败");
  return data;
}

export async function fetchSemanticVersions(): Promise<SemanticVersionItem[]> {
  const res = await apiFetch("/api/v1/semantic/versions");
  return res.ok ? res.json() : [];
}

export async function rollbackSemanticVersion(
  versionId: number,
): Promise<{ ok: boolean; domain: string; yaml_text: string }> {
  const res = await apiFetch(`/api/v1/semantic/versions/${versionId}/rollback`, {
    method: "POST",
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "版本回滚失败");
  return data;
}

export async function fetchAuditLogs(params?: {
  limit?: number;
  action?: string;
  status?: string;
}): Promise<AuditEventItem[]> {
  const sp = new URLSearchParams();
  if (params?.limit) sp.set("limit", String(params.limit));
  if (params?.action) sp.set("action", params.action);
  if (params?.status) sp.set("status", params.status);
  const res = await apiFetch(`/api/v1/audit/logs?${sp.toString()}`);
  return res.ok ? res.json() : [];
}

export async function runHarnessSuite(): Promise<HarnessReport> {
  const res = await apiFetch("/api/v1/harness/run", { method: "POST" });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Harness 执行失败");
  return data;
}

export async function fetchRecentTraces(onlyErrors = false): Promise<TraceRecordItem[]> {
  const res = await apiFetch(`/api/v1/debug/traces?limit=30&only_errors=${onlyErrors}`);
  return res.ok ? res.json() : [];
}

export async function discoverStudioDatabases(payload: {
  dialect: "mysql" | "postgres";
  host: string;
  port?: number;
  username: string;
  password: string;
}): Promise<{ dialect: string; host: string; port: number; databases: string[] }> {
  const res = await apiFetch("/api/v1/studio/datasource/databases", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "连接数据库服务器失败");
  return data;
}

export interface SystemLogItem {
  ts: string;
  level: string;
  logger: string;
  message: string;
}

export async function fetchSystemLogs(limit = 100): Promise<SystemLogItem[]> {
  const res = await apiFetch(`/api/v1/system/logs?limit=${limit}`);
  return res.ok ? res.json() : [];
}

export async function sendTraceToFeedback(traceId: string): Promise<void> {
  const res = await apiFetch(`/api/v1/harness/traces/${encodeURIComponent(traceId)}/to-feedback`, {
    method: "POST",
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "转入校准队列失败");
  }
}

export interface EmbedSessionInfo {
  valid: boolean;
  token_type: string;
  user_id: string;
  roles: string[];
  allowed_datasets: string[] | null;
  allow_exploratory_sql: boolean;
  domain: string;
  expires_at: string | null;
}

export interface EmbedTokenResponse {
  token: string;
  expires_at: string;
  ttl_seconds: number;
  roles: string[];
  allowed_datasets: string[] | null;
  embed_url: string;
  iframe_html: string;
  script_snippet: string;
}

export async function verifyEmbedToken(): Promise<EmbedSessionInfo> {
  const res = await apiFetch("/api/v1/embed/verify", { headers: authHeaders() });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "嵌入令牌无效或已过期");
  return data;
}

export async function issueEmbedToken(payload: {
  user_id: string;
  roles: string[];
  allowed_datasets: string[] | null;
  ttl_seconds: number;
  allowed_origins: string[];
  theme: "light" | "dark";
  title: string;
}): Promise<EmbedTokenResponse> {
  const res = await apiFetch("/api/v1/embed/tokens", {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "签发嵌入令牌失败");
  return data;
}

export interface WorkspaceStatus {
  workspace_mode: "clean" | "demo";
  has_datasource: boolean;
  has_semantic_model: boolean;
  has_llm: boolean;
  domain: string;
  datasource: string;
  active_model: string;
  llm_mode: "llm" | "demo";
}

export async function fetchWorkspaceStatus(): Promise<WorkspaceStatus> {
  const res = await apiFetch("/api/v1/workspace/status");
  if (!res.ok) throw new Error("获取工作区状态失败");
  return res.json();
}

export async function enableDemoWorkspace(): Promise<WorkspaceStatus> {
  const res = await apiFetch("/api/v1/workspace/demo/enable", { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "启用演示沙箱失败");
  return data;
}

export async function disableDemoWorkspace(): Promise<WorkspaceStatus> {
  const res = await apiFetch("/api/v1/workspace/demo/disable", { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "退出演示沙箱失败");
  return data;
}

export async function resetDemoWorkspace(): Promise<WorkspaceStatus> {
  const res = await apiFetch("/api/v1/workspace/demo/reset", { method: "POST" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "重置演示沙箱失败");
  return data;
}

export function computeDefaultPeriods(datasetName?: string, latestTs?: string | null) {
  if (datasetName === "sales_order") {
    return {
      baseStart: "2026-01-01",
      baseEnd: "2026-02-28",
      currStart: "2026-03-01",
      currEnd: "2026-04-30",
    };
  }
  const anchor = latestTs ? new Date(latestTs.slice(0, 10)) : new Date();
  const valid = !Number.isNaN(anchor.getTime()) ? anchor : new Date();
  const y = valid.getFullYear();
  const m = valid.getMonth();
  const fmt = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return {
    baseStart: fmt(new Date(y, m - 1, 1)),
    baseEnd: fmt(new Date(y, m, 0)),
    currStart: fmt(new Date(y, m, 1)),
    currEnd: fmt(new Date(y, m + 1, 0)),
  };
}
