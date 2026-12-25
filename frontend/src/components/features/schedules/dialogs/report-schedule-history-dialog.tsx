"use client";

import Link from "next/link";
import { Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import { useReportScheduleRunsQuery } from "../hooks/use-report-schedules-query";
import type { ReportSchedule, ReportScheduleRun } from "../types/report-schedule";

const DATE_TIME = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function deliveries(run: ReportScheduleRun): string {
  const done = [run.emailed ? "emailed" : null, run.posted ? "announced" : null];
  return done.filter(Boolean).join(", ");
}

interface ReportScheduleHistoryDialogProps {
  schedule: ReportSchedule;
  onOpenChange: (open: boolean) => void;
}

export function ReportScheduleHistoryDialog({
  schedule,
  onOpenChange,
}: ReportScheduleHistoryDialogProps) {
  const { data: runs, isLoading, error } = useReportScheduleRunsQuery(schedule.id);

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[80vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{schedule.name || schedule.report_name}</DialogTitle>
          <DialogDescription>The last executions of this schedule.</DialogDescription>
        </DialogHeader>
        {isLoading ? (
          <Loader2 aria-label="Loading" className="mx-auto size-5 animate-spin" />
        ) : error && !runs ? (
          <p className="text-sm text-destructive">{error.message}</p>
        ) : !runs || runs.length === 0 ? (
          <p className="text-sm text-muted-foreground">Not executed yet.</p>
        ) : (
          <ul className="divide-y">
            {runs.map((run) => (
              <li className="space-y-1 py-2 text-sm" key={run.id}>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={run.status === "failed" ? "destructive" : "secondary"}>
                    {run.status}
                  </Badge>
                  <span>{DATE_TIME.format(new Date(run.started_at))}</span>
                  <span className="text-muted-foreground">
                    {run.trigger === "manual" ? "run now" : "scheduled"}
                  </span>
                  <span className="text-muted-foreground">{deliveries(run)}</span>
                  {run.snapshot_id !== null ? (
                    <Link className="ml-auto underline" href="/reports">
                      Snapshot #{run.snapshot_id}
                    </Link>
                  ) : null}
                </div>
                {run.error ? <p className="text-destructive">{run.error}</p> : null}
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}
