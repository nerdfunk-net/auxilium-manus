"use client";

import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { ScheduleCalendarEvent } from "@/components/features/schedules/types/schedule-calendar";

const DATE_TIME = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});

function formatInstant(iso: string): string {
  return DATE_TIME.format(new Date(iso));
}

function describeTime(event: ScheduleCalendarEvent): string {
  if (event.kind === "planned") return `Scheduled start ${formatInstant(event.start)}`;
  const stop = event.end ? formatInstant(event.end) : "still running";
  return `${formatInstant(event.start)} – ${stop}`;
}

/** A report execution has no run page: its history is on the schedule. */
function opensSchedules(event: ScheduleCalendarEvent): boolean {
  return event.kind === "planned" || event.target === "report";
}

interface ScheduleEventDialogProps {
  event: ScheduleCalendarEvent | null;
  onOpenChange: (open: boolean) => void;
}

export function ScheduleEventDialog({ event, onOpenChange }: ScheduleEventDialogProps) {
  return (
    <Dialog onOpenChange={onOpenChange} open={event !== null}>
      <DialogContent>
        {event ? (
          <>
            <DialogHeader>
              <DialogTitle>{event.workflow_name}</DialogTitle>
              <DialogDescription>{describeTime(event)}</DialogDescription>
            </DialogHeader>
            <dl className="grid grid-cols-[7rem_1fr] gap-y-2 text-sm">
              <dt className="text-muted-foreground">Schedule</dt>
              <dd>{event.schedule_name ?? (event.schedule_id ? `#${event.schedule_id}` : "–")}</dd>
              <dt className="text-muted-foreground">Type</dt>
              <dd>
                <Badge variant={event.kind === "planned" ? "outline" : "secondary"}>
                  {event.kind === "planned" ? "Planned" : (event.status ?? "run")}
                </Badge>
              </dd>
              {event.run_id !== null ? (
                <>
                  <dt className="text-muted-foreground">Run</dt>
                  <dd>#{event.run_id}</dd>
                </>
              ) : null}
            </dl>
            <DialogFooter>
              <Button asChild variant="outline">
                <Link href={opensSchedules(event) ? "/schedules" : "/workflows/runs"}>
                  {opensSchedules(event) ? "Open schedules" : "Open runs"}
                </Link>
              </Button>
            </DialogFooter>
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
