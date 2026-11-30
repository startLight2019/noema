import type {
  BoardCardLive,
  DocCitation,
  FeedbackItem,
  PulseAlertItem,
  PulseRuleItem,
  QueryContract,
  SemanticDomainMeta,
  TrustedAssetItem,
  WhyReport,
} from "./types";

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
  const headers: Record<string, string> = { "Content-Type": "application/json" };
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
    headers: { "Content-Type": "application/json" },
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
    headers: { "Content-Type": "application/json" },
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
  const res = await fetch("/api/v1/board/cards?live=true");
  return res.ok ? res.json() : [];
}

export async function pinBoardCard(title: string, contract: QueryContract): Promise<void> {
  const res = await fetch("/api/v1/board/cards", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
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
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  if (!res.ok) throw new Error("Pulse run failed");
  return res.json();
}
