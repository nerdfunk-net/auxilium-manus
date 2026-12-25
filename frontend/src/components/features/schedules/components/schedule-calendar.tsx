"use client";

import type { DatesSetArg, EventClickArg } from "@fullcalendar/core";
import dayGridPlugin from "@fullcalendar/daygrid";
import listPlugin from "@fullcalendar/list";
import FullCalendar from "@fullcalendar/react";
import timeGridPlugin from "@fullcalendar/timegrid";
import { Loader2 } from "lucide-react";
import { useCallback, useMemo, useState } from "react";

import { toCalendarEvent } from "@/components/features/schedules/components/schedule-calendar-events";
import { ScheduleEventDialog } from "@/components/features/schedules/dialogs/schedule-event-dialog";
import type { ScheduleCalendarEvent } from "@/components/features/schedules/types/schedule-calendar";
import { useDashboardScheduleCalendarQuery } from "@/hooks/queries/use-dashboard-schedule-calendar-query";

import "./schedule-calendar.css";

const PLUGINS = [dayGridPlugin, timeGridPlugin, listPlugin];
const HEADER_TOOLBAR = {
  left: "prev,next today",
  center: "title",
  right: "dayGridMonth,timeGridWeek,listWeek",
};
const BUTTON_TEXT = { today: "Today", month: "Month", week: "Week", list: "List" };
const TIME_FORMAT = { hour: "2-digit", minute: "2-digit", hour12: false } as const;
// Planned fires have no end (the run length is unknown), so they render as a short block.
const PLANNED_DURATION = "00:30";

const LEGEND = [
  { variant: "planned", label: "Planned (start time only)" },
  { variant: "success", label: "Succeeded" },
  { variant: "failed", label: "Failed" },
  { variant: "running", label: "Running" },
] as const;

interface ScheduleCalendarProps {
  /** CSS height of the calendar: "100%" inside a dashboard card, "auto" on a page. */
  height?: string | number;
}

export function ScheduleCalendar({ height = "100%" }: ScheduleCalendarProps) {
  const [range, setRange] = useState<{ start: string; end: string } | null>(null);
  const [selected, setSelected] = useState<ScheduleCalendarEvent | null>(null);
  const { data, isFetching, error } = useDashboardScheduleCalendarQuery(range);

  const events = useMemo(() => (data?.events ?? []).map(toCalendarEvent), [data]);

  const handleDatesSet = useCallback((arg: DatesSetArg) => {
    const next = { start: arg.start.toISOString(), end: arg.end.toISOString() };
    setRange((current) =>
      current && current.start === next.start && current.end === next.end ? current : next,
    );
  }, []);

  const handleEventClick = useCallback((arg: EventClickArg) => {
    setSelected(arg.event.extendedProps.event as ScheduleCalendarEvent);
  }, []);

  const handleDialogOpenChange = useCallback((open: boolean) => {
    if (!open) setSelected(null);
  }, []);

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {LEGEND.map((item) => (
          <span className="flex items-center gap-1.5" key={item.variant}>
            <span className={`manus-calendar-legend-dot manus-calendar-legend-dot--${item.variant}`} />
            {item.label}
          </span>
        ))}
        {isFetching ? <Loader2 aria-label="Loading" className="size-3.5 animate-spin" /> : null}
        {error ? <span className="text-destructive">{error.message}</span> : null}
        {data?.truncated ? (
          <span className="text-warning-foreground">Too many planned runs to show them all.</span>
        ) : null}
      </div>
      <div className="manus-calendar min-h-0 flex-1">
        <FullCalendar
          buttonText={BUTTON_TEXT}
          datesSet={handleDatesSet}
          defaultTimedEventDuration={PLANNED_DURATION}
          dayMaxEvents
          displayEventEnd
          eventClick={handleEventClick}
          eventDisplay="block"
          eventTimeFormat={TIME_FORMAT}
          events={events}
          firstDay={1}
          headerToolbar={HEADER_TOOLBAR}
          height={height}
          initialView="dayGridMonth"
          nowIndicator
          plugins={PLUGINS}
          slotLabelFormat={TIME_FORMAT}
        />
      </div>
      <ScheduleEventDialog event={selected} onOpenChange={handleDialogOpenChange} />
    </div>
  );
}
