/** Mirrors backend/models/report_schedules.py. */

import type { ScheduleType } from "./schedule";

export type ExecutionStatus = "queued" | "running" | "success" | "failed";

export interface EmailDelivery {
  to: string[];
  subject: string | null;
  message: string | null;
  attach_pdf: boolean;
  attach_csv: boolean;
}

export interface MattermostDelivery {
  mattermost_source_id: string;
  team_name: string;
  channel_name: string;
  message: string;
}

export interface ReportSchedule {
  id: number;
  definition_id: number;
  report_name: string;
  name: string | null;
  schedule_type: ScheduleType;
  cron_expression: string | null;
  run_at: string | null;
  enabled: boolean;
  email: EmailDelivery | null;
  mattermost: MattermostDelivery | null;
  /** The caller is the creator or an administrator. Without `reports:write` the email's
   * recipients, subject and note arrive empty. */
  can_manage: boolean;
  last_triggered_at: string | null;
  last_status: ExecutionStatus | null;
  created_at: string;
  updated_at: string;
}

/** For an update, an omitted delivery is kept and `null` removes it. */
export interface ReportScheduleInput {
  definition_id?: number;
  name?: string | null;
  schedule_type?: ScheduleType;
  cron_expression?: string | null;
  run_at?: string | null;
  enabled?: boolean;
  email?: EmailDelivery | null;
  mattermost?: MattermostDelivery | null;
}

export interface ReportScheduleRun {
  id: number;
  status: ExecutionStatus;
  trigger: "schedule" | "manual";
  snapshot_id: number | null;
  emailed: boolean;
  posted: boolean;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}
