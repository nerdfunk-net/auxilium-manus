"use client";

import { useCallback, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import { ReportScheduleEditorDialog } from "./dialogs/report-schedule-editor-dialog";
import { ReportScheduleHistoryDialog } from "./dialogs/report-schedule-history-dialog";
import { useReportScheduleMutations } from "./hooks/use-report-schedule-mutations";
import type { ReportSchedule } from "./types/report-schedule";

type Open =
  | { kind: "create" }
  | { kind: "edit" | "history" | "run" | "delete"; schedule: ReportSchedule }
  | null;

/** What the report rows of the schedule list can do, and which dialog is open. */
export function useReportScheduleActions() {
  const { updateSchedule, deleteSchedule, runNow } = useReportScheduleMutations();
  const [open, setOpen] = useState<Open>(null);

  const close = useCallback(() => setOpen(null), []);
  const openCreate = useCallback(() => setOpen({ kind: "create" }), []);
  const openEdit = useCallback(
    (schedule: ReportSchedule) => setOpen({ kind: "edit", schedule }),
    [],
  );
  const showHistory = useCallback(
    (schedule: ReportSchedule) => setOpen({ kind: "history", schedule }),
    [],
  );
  const askRun = useCallback((schedule: ReportSchedule) => setOpen({ kind: "run", schedule }), []);
  const askDelete = useCallback(
    (schedule: ReportSchedule) => setOpen({ kind: "delete", schedule }),
    [],
  );
  const toggle = useCallback(
    (schedule: ReportSchedule, enabled: boolean) =>
      updateSchedule.mutate({ id: schedule.id, data: { enabled } }),
    [updateSchedule],
  );

  return useMemo(
    () => ({
      open,
      close,
      openCreate,
      openEdit,
      showHistory,
      askRun,
      askDelete,
      toggle,
      deleteSchedule,
      runNow,
      runPending: runNow.isPending,
    }),
    [
      open,
      close,
      openCreate,
      openEdit,
      showHistory,
      askRun,
      askDelete,
      toggle,
      deleteSchedule,
      runNow,
    ],
  );
}

export function ReportScheduleDialogs({
  actions,
}: {
  actions: ReturnType<typeof useReportScheduleActions>;
}) {
  const { open, close, deleteSchedule, runNow } = actions;
  if (!open) return null;
  const handleOpenChange = (next: boolean) => {
    if (!next) close();
  };

  if (open.kind === "create") {
    return <ReportScheduleEditorDialog onOpenChange={handleOpenChange} />;
  }
  if (open.kind === "edit") {
    return (
      <ReportScheduleEditorDialog onOpenChange={handleOpenChange} schedule={open.schedule} />
    );
  }
  if (open.kind === "history") {
    return (
      <ReportScheduleHistoryDialog onOpenChange={handleOpenChange} schedule={open.schedule} />
    );
  }

  const isDelete = open.kind === "delete";
  const mutation = isDelete ? deleteSchedule : runNow;
  const name = open.schedule.name || open.schedule.report_name;
  return (
    <Dialog open onOpenChange={(next) => !next && !mutation.isPending && close()}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>{isDelete ? "Delete report schedule?" : "Run report now?"}</DialogTitle>
          <DialogDescription>
            {isDelete
              ? `This removes the timer and history of “${name}”. The report is not deleted.`
              : `This generates and delivers “${name}” immediately. The schedule is not changed.`}
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="outline" disabled={mutation.isPending} onClick={close}>
            Cancel
          </Button>
          <Button
            type="button"
            variant={isDelete ? "destructive" : "default"}
            disabled={mutation.isPending}
            onClick={() => mutation.mutate(open.schedule.id, { onSettled: close })}
          >
            {isDelete ? "Delete" : "Run now"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
