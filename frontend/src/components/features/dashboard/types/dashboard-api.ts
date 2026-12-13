import type { WorkflowVisibility } from "@/components/features/workflows/types/workflow-persistence";

export type ScheduleType = "cron" | "once";

export interface DashboardScheduleItem {
  schedule_id: number;
  workflow_id: number;
  workflow_name: string;
  workflow_visibility: WorkflowVisibility;
  schedule_type: ScheduleType;
  cron_expression: string | null;
  run_at: string | null;
  next_run_at: string | null;
  last_triggered_at: string | null;
}

export interface DashboardScheduleListResponse {
  schedules: DashboardScheduleItem[];
}

export interface DashboardRunItem {
  run_id: number;
  workflow_id: number;
  workflow_name: string;
  status: string;
  trigger_type: string;
  triggered_by_username: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface DashboardRecentRunsResponse {
  runs: DashboardRunItem[];
}

export interface DashboardNotificationItem {
  id: number;
  run_id: number;
  workflow_id: number;
  workflow_name: string;
  workflow_owner_username: string | null;
  device_name: string | null;
  severity: string;
  message: string;
  created_at: string;
}

export interface DashboardNotificationListResponse {
  notifications: DashboardNotificationItem[];
}

export type RunsGranularity = "hour" | "day" | "week" | "month";
export type RunsRange = "24h" | "7d" | "30d" | "90d";

export interface DashboardRunsWorkflow {
  /** 0 is the folded "Other" series. */
  workflow_id: number;
  workflow_name: string;
}

export interface DashboardRunsBucket {
  bucket_start: string;
  counts: Record<string, number>;
}

export interface DashboardRunsTimeseriesResponse {
  granularity: RunsGranularity;
  range: RunsRange;
  range_start: string;
  range_end: string;
  workflows: DashboardRunsWorkflow[];
  buckets: DashboardRunsBucket[];
}

export interface DashboardKpiWindow {
  total: number;
  success: number;
  failed: number;
  /** Distinct workflows that ran in the window. */
  workflows: number;
}

export interface DashboardRunKpisResponse {
  range: RunsRange;
  current: DashboardKpiWindow;
  previous: DashboardKpiWindow;
  active_schedules: number;
}

export type RunsStatusSeries = "success" | "failed" | "cancelled" | "active";

export interface DashboardRunsStatusBucket {
  bucket_start: string;
  counts: Record<RunsStatusSeries, number>;
}

export interface DashboardRunsStatusTimeseriesResponse {
  granularity: RunsGranularity;
  range: RunsRange;
  range_start: string;
  range_end: string;
  buckets: DashboardRunsStatusBucket[];
}

export type DeviceDataMode =
  | "count_by_value"
  | "count_records"
  | "sum"
  | "avg"
  | "min"
  | "max"
  | "value";

export interface DashboardDeviceDataKey {
  storage_key: string;
  records: number;
}

export interface DashboardDeviceDataKeysResponse {
  keys: DashboardDeviceDataKey[];
}

export interface DashboardDeviceDataPathsResponse {
  storage_key: string;
  paths: string[];
}

export interface DashboardDeviceDataGroup {
  value: string;
  count: number;
  /** The bucket that folds every value beyond the group cap; `value` is then only a label. */
  other: boolean;
}

export interface DashboardDeviceDataResponse {
  mode: DeviceDataMode;
  storage_key: string;
  attribute_path: string;
  total_records: number;
  matched: number | null;
  skipped: number;
  groups: DashboardDeviceDataGroup[];
  number: number | null;
  value: string | null;
  device_name: string | null;
  updated_at: string | null;
  truncated: boolean;
}

export interface DeviceDataQueryParams {
  storageKey: string;
  mode: DeviceDataMode;
  attributePath: string;
  matchValue: string;
  deviceName: string;
}
