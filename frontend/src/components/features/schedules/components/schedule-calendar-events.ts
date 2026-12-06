import type { EventInput } from "@fullcalendar/core";

import type { ScheduleCalendarEvent } from "@/components/features/schedules/types/schedule-calendar";

export type CalendarVariant = "planned" | "success" | "failed" | "running" | "neutral";

const RUNNING_STATUSES = new Set(["pending", "running", "paused"]);

export function variantOf(event: ScheduleCalendarEvent): CalendarVariant {
  if (event.kind === "planned") return "planned";
  if (event.status === "success") return "success";
  if (event.status === "failed") return "failed";
  if (event.status && RUNNING_STATUSES.has(event.status)) return "running";
  return "neutral";
}

export function eventTitle(event: ScheduleCalendarEvent): string {
  return event.schedule_name
    ? `${event.workflow_name} · ${event.schedule_name}`
    : event.workflow_name;
}

/**
 * A past run keeps its real start and stop; a planned fire only has a start (nobody knows how
 * long the run will take), so it gets no `end` and renders as a short block.
 */
export function toCalendarEvent(event: ScheduleCalendarEvent): EventInput {
  return {
    id: event.id,
    title: eventTitle(event),
    start: event.start,
    end: event.end ?? undefined,
    classNames: ["manus-event", `manus-event--${variantOf(event)}`],
    extendedProps: { event },
  };
}
