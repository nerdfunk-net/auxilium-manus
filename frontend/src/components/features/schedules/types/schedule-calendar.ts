export type CalendarEventKind = "run" | "planned";

/** A past run (real start and stop) or a planned fire (start only: the duration is unknown). */
export interface ScheduleCalendarEvent {
  id: string;
  kind: CalendarEventKind;
  workflow_id: number;
  workflow_name: string;
  schedule_id: number | null;
  schedule_name: string | null;
  start: string;
  end: string | null;
  status: string | null;
  run_id: number | null;
}

export interface ScheduleCalendarResponse {
  range_start: string;
  range_end: string;
  /** Planned occurrences were cut at the backend cap (very frequent cron over a long range). */
  truncated: boolean;
  events: ScheduleCalendarEvent[];
}
