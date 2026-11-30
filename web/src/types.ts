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

export interface QueryContract {
  track?: "governed";
  dataset: string;
  metrics: string[];
  dimensions: string[];
  time_grain?: "day" | "week" | "month" | "quarter" | "year" | null;
  filters: FilterClause[];
  order_by: OrderClause[];
  limit: number;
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
  clarification: ClarificationPayload | null;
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
