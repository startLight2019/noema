export interface DimensionMeta {
  name: string;
  column: string;
  type: string;
  aliases: string[];
  sample_values: string[];
}

export interface MetricMeta {
  name: string;
  label: string;
  expression: string;
  aliases: string[];
  additive: boolean;
  unit: string;
}

export interface DatasetMeta {
  name: string;
  table: string;
  description: string;
  default_time_field: string | null;
  dimensions: DimensionMeta[];
  metrics: MetricMeta[];
}

export interface SemanticDomainMeta {
  version: number;
  domain: string;
  description: string;
  datasets: DatasetMeta[];
}

export interface FilterClause {
  field: string;
  op: string;
  value: unknown;
}

export interface OrderClause {
  field: string;
  direction: "asc" | "desc";
}

export interface TimeRange {
  start: string;
  end: string;
  field?: string | null;
}

export interface QueryContract {
  track?: "governed";
  dataset: string;
  metrics: string[];
  dimensions: string[];
  time_range?: TimeRange | null;
  time_grain?: "day" | "week" | "month" | "quarter" | "year" | null;
  filters: FilterClause[];
  order_by: OrderClause[];
  limit: number;
}

export type ErrorCategory =
  | "permission_denied"
  | "network_error"
  | "llm_http_error"
  | "validation_error"
  | "db_error"
  | "unknown_error";

export interface ErrorDetail {
  trace_id: string;
  category: ErrorCategory;
  stage: string;
  model: string;
  dialect: string;
  attempts: number;
  summary: string;
  raw_error: string;
  hint: string;
  attempt_errors: string[];
  timestamp: string;
}

export interface CompiledMeta {
  track: "governed" | "exploratory";
  dialect: string;
  sql: string;
  tables: string[];
  applied_row_policies: string[];
}

export interface ClarificationOption {
  id: string;
  label: string;
  description: string;
}

export interface ClarificationPayload {
  question: string;
  reason: string;
  options: ClarificationOption[];
}

export interface DocCitation {
  source: string;
  heading: string;
  content: string;
  score: number;
}

export interface WhyBreakdownRow {
  group: string;
  base: number;
  current: number;
  delta: number;
  share_of_net_delta: number | null;
  direction: "increase" | "decrease" | "flat";
}

export interface WhyDimensionBreakdown {
  dimension: string;
  attribution: {
    total_base: number;
    total_current: number;
    total_delta: number;
    rows: WhyBreakdownRow[];
  };
  verification: { passed: boolean; checked_count: number };
  top_driver: string | null;
  top_drag: string | null;
}

export interface WhyReport {
  dataset: string;
  metric: string;
  overall: {
    current: number;
    previous: number;
    delta: number;
    pct_change: number | null;
    direction: "increase" | "decrease" | "flat";
  };
  breakdowns: WhyDimensionBreakdown[];
  primary_driver_dimension: string | null;
  all_claims_verified: boolean;
  narrative_summary: string;
}

export interface ProgressStep {
  key: string;
  step: string;
  label: string;
  detail: string;
  status: "running" | "done" | "error";
  attempt: number;
  durationMs: number;
  startedAt: number;
}

export interface TurnItem {
  id: string;
  question: string;
  loading: boolean;
  steps: string[];
  source: "trusted_asset" | "governed" | "exploratory" | "clarify" | "error";
  summary: string;
  contract: QueryContract | null;
  compiled: CompiledMeta | null;
  columns: string[];
  rows: Record<string, unknown>[];
  snapshot_hash: string;
  doc_citations: DocCitation[];
  clarification: ClarificationPayload | null;
  error_detail?: ErrorDetail | null;
  timeline: ProgressStep[];
  startedAt: number;
  totalMs?: number;
}

export interface BoardCardLive {
  id: string;
  title: string;
  contract: QueryContract;
  created_at: string;
  error?: string;
  execution?: {
    columns: string[];
    rows: Record<string, unknown>[];
    row_count: number;
    snapshot_hash: string;
  };
}

export interface PulseRuleItem {
  id: string;
  name: string;
  dataset: string;
  metric: string;
  base_period: { start: string; end: string };
  current_period: { start: string; end: string };
  threshold_pct: number;
  direction: "any" | "drop" | "spike";
}

export interface PulseAlertItem {
  rule_id: string;
  rule_name: string;
  triggered: boolean;
  severity: "info" | "warning" | "critical";
  overall: {
    current: number;
    previous: number;
    delta: number;
    pct_change: number | null;
  };
  why_report?: WhyReport | null;
  markdown_brief: string;
  evaluated_at: string;
}

export interface TrustedAssetItem {
  id: string;
  title: string;
  trigger_phrases: string[];
  description: string;
  contract: QueryContract;
}

export interface FeedbackItem {
  id: number;
  session_id: string;
  question: string;
  sql: string;
  contract: QueryContract | null;
  note: string;
  status: "pending" | "approved" | "dismissed";
  created_at: string;
}
