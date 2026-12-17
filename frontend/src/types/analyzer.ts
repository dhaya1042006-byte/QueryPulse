export interface QueryPreset {
  id: string;
  title: string;
  tag: string;
  description: string;
  ddl: string;
  query: string;
  row_count: number;
}

export interface PlanNodeData {
  id: string;
  node_type: string;
  relation_name: string | null;
  alias: string | null;
  index_name: string | null;
  filter: string | null;
  index_cond: string | null;
  hash_cond: string | null;
  join_type: string | null;
  sort_key: string[];
  startup_cost: number;
  total_cost: number;
  plan_rows: number;
  actual_rows: number;
  actual_loops: number;
  rows_removed_by_filter?: number;
  heap_fetches?: number | null;
  inclusive_time_ms: number;
  exclusive_time_ms: number;
  time_percent: number;
  shared_hit_blocks: number;
  shared_read_blocks: number;
  temp_written_blocks: number;
  is_cardinality_mismatch: boolean;
  is_bottleneck: boolean;
  children: PlanNodeData[];
}

export interface PlanSummary {
  execution_time_ms: number;
  planning_time_ms: number;
  total_buffers_hit: number;
  total_buffers_read: number;
  total_temp_blocks: number;
  median_runs?: number;
  min_execution_ms?: number | null;
  max_execution_ms?: number | null;
  root: PlanNodeData;
  raw_plan?: Record<string, unknown>;
}

export interface IndexRecommendation {
  index_name: string;
  table_name: string;
  columns: string[];
  include_columns: string[];
  partial_predicate: string | null;
  create_sql: string;
  rationale: string;
}

export interface QueryWarning {
  severity: "warning" | "info";
  title: string;
  detail: string;
  suggestion: string;
}

export interface ComparisonMetrics {
  before_execution_ms: number;
  after_execution_ms: number;
  speedup_factor: number;
  before_buffers_total: number;
  after_buffers_total: number;
  index_size_bytes: number;
  before_root_op: string;
  after_root_op: string;
}

export interface IntrospectedColumn {
  name: string;
  data_type: string;
  nullable: boolean;
  is_primary_key: boolean;
}

export interface IntrospectedIndex {
  name: string;
  definition: string;
}

export interface IntrospectedTable {
  schema_name: string;
  name: string;
  row_estimate: number;
  columns: IntrospectedColumn[];
  indexes: IntrospectedIndex[];
}

export interface SchemaCatalog {
  schema_name: string;
  database_engine: string;
  has_hypopg: boolean;
  tables: IntrospectedTable[];
  generated_ddl: string;
}

export interface RewriteChange {
  rule_name: string;
  original_sql: string;
  rewritten_sql: string;
  reason: string;
}

export interface QueryRewriteResult {
  rewritten_query: string;
  changes: RewriteChange[];
  rewritten_only_ms: number | null;
  rewritten_with_index_ms: number | null;
}

export interface AnalyzeResponse {
  run_id: string;
  mode: "sandbox" | "external";
  schema_name: string;
  connection_label: string;
  seeded_tables: Record<string, number>;
  catalog: SchemaCatalog;
  baseline_plan: PlanSummary;
  after_plan: PlanSummary | null;
  recommendations: IndexRecommendation[];
  warnings: QueryWarning[];
  comparison: ComparisonMetrics | null;
  rewrite?: QueryRewriteResult | null;
}

export interface CustomIndexBenchmarkResponse {
  after_plan: PlanSummary;
  comparison: ComparisonMetrics;
  tested_indexes: string[];
}

export interface HistoryItemSummary {
  id: string;
  created_at: string;
  title: string;
  mode: "sandbox" | "external";
  connection_label: string;
  query: string;
  before_ms: number;
  after_ms: number | null;
  speedup_factor: number | null;
}

export interface HistoryItemDetail extends HistoryItemSummary {
  ddl: string;
  row_count: number;
  result_json: AnalyzeResponse;
}

export interface UserOut {
  id: string;
  name: string;
  email: string;
  created_at: string;
}

export interface AuthResponse {
  token: string;
  user: UserOut;
}
