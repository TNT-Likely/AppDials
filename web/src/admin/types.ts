/** 管理侧的 API 形状（与 src/schemas.py 一一对应）。 */

export interface FieldSpec {
  key: string;
  label: string;
  type: "text" | "secret" | "file";
  required: boolean;
  help: string;
  placeholder: string;
}

export interface CollectorSpec {
  key: string;
  name: string;
  scope: "connection" | "target";
  default_cron: string;
  description: string;
}

export interface Provider {
  key: string;
  name: string;
  credential_fields: FieldSpec[];
  target_field: FieldSpec;
  collectors: CollectorSpec[];
}

export interface Connection {
  id: number;
  provider: string;
  key: string;
  name: string;
  enabled: boolean;
  credentials: Record<string, string>;
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_error: string | null;
}

export interface TestResult {
  ok: boolean;
  message: string;
  duration_ms: number;
  detail: Record<string, unknown>;
}

export interface TargetRow {
  id: number;
  connection_id: number;
  provider: string;
  connection_name: string;
  external_id: string;
  config: Record<string, unknown>;
  enabled: boolean;
}

export interface AppRow {
  id: number;
  key: string;
  name: string;
  icon: string | null;
  sort: number;
  enabled: boolean;
  targets: TargetRow[];
}

export interface CollectorRow {
  id: number;
  collector_key: string;
  provider: string;
  name: string;
  scope_label: string;
  cron: string | null;
  effective_cron: string;
  enabled: boolean;
  next_run_at: string | null;
  last_run_id: number | null;
  last_run_at: string | null;
  last_status: string | null;
  last_fetched: number | null;
  last_error: string | null;
  last_rebuild_status?: string | null;
  last_stats?: Record<string, unknown>;
}

export interface RunRow {
  id: number;
  collector_key: string;
  trigger: string;
  status: string;
  trace_id: string;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  fetched: number;
  skipped: number;
  error: string | null;
  stats: Record<string, unknown>;
  rebuild_status: string | null;
}

export interface ChannelType {
  key: string;
  name: string;
  fields: FieldSpec[];
}

export interface ChannelRow {
  id: number;
  type: string;
  type_name: string;
  name: string;
  enabled: boolean;
  config: Record<string, string>;
  subscription_count: number;
}

export interface SubscriptionRow {
  id: number;
  channel_id: number;
  channel_name: string;
  app_id: number;
  app_name: string;
  cadence: string;
  cron: string | null;
  effective_cron: string;
  enabled: boolean;
  last_sent_at: string | null;
  last_status: string | null;
  last_error: string | null;
}

export interface DoctorCheck {
  name: string;
  status: "ok" | "warn" | "fail";
  detail: string;
  hint: string;
}
