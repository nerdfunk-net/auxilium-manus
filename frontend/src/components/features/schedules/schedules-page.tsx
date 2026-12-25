"use client";

import { useCallback, useState } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { CalendarClock, FolderOpen, Loader2, Pencil, Play, PlayCircle, Plus, Trash2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useWorkflowBuilderStore } from "@/components/features/workflows/hooks/use-workflow-builder-store";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { ReportScheduleRow } from "./components/report-schedule-row";
import { describeTiming } from "./components/schedule-timing-fields";
import { ReportScheduleDialogs, useReportScheduleActions } from "./report-schedule-actions";
import { ScheduleEditorDialog } from "./dialogs/schedule-editor-dialog";
import { useReportSchedulesQuery } from "./hooks/use-report-schedules-query";
import { useSchedulesQuery } from "./hooks/use-schedules-query";
import { useScheduleMutations } from "./hooks/use-schedule-mutations";
import type { WorkflowSchedule } from "./types/schedule";

// FullCalendar is large: load it only when the Calendar tab is opened.
const ScheduleCalendar = dynamic(
  () => import("./components/schedule-calendar").then((m) => m.ScheduleCalendar),
  { ssr: false },
);

type ScheduleView = "list" | "calendar";

function describeParams(schedule: WorkflowSchedule): string {
  const entries = Object.entries(schedule.run_inputs ?? {});
  if (entries.length === 0) return "—";
  const show = (v: unknown) => (typeof v === "object" ? JSON.stringify(v) : String(v));
  return entries.map(([k, v]) => `${k}=${show(v)}`).join(", ");
}

interface PendingWorkflowNav {
  workflowId: number;
  workflowName: string;
  thenRuns: boolean;
}

export function SchedulesPage() {
  const router = useRouter();
  const user = useAuthStore((state) => state.user);
  const canWorkflows = hasPermission(user, "workflows", "execute");
  const canReadReports = hasPermission(user, "reports", "read");
  const canWriteReports = hasPermission(user, "reports", "write");
  const workflowSchedules = useSchedulesQuery({ enabled: canWorkflows });
  const reportSchedules = useReportSchedulesQuery({ enabled: canReadReports });
  const schedules = workflowSchedules.data;
  const isLoading = workflowSchedules.isLoading || reportSchedules.isLoading;
  const error = workflowSchedules.error ?? reportSchedules.error;
  const reports = useReportScheduleActions();
  const { updateSchedule, deleteSchedule, runNow } = useScheduleMutations();

  const builderWorkflowId = useWorkflowBuilderStore((state) => state.workflowId);
  const builderIsDirty = useWorkflowBuilderStore((state) => state.isDirty);
  const requestWorkflowLoad = useWorkflowBuilderStore((state) => state.requestWorkflowLoad);

  const [view, setView] = useState<ScheduleView>("list");
  const [editorOpen, setEditorOpen] = useState(false);
  const [editing, setEditing] = useState<WorkflowSchedule | null>(null);
  const [pendingDelete, setPendingDelete] = useState<WorkflowSchedule | null>(null);
  const [pendingRun, setPendingRun] = useState<WorkflowSchedule | null>(null);
  const [pendingNav, setPendingNav] = useState<PendingWorkflowNav | null>(null);

  const goToBuilder = useCallback(
    (workflowId: number, thenRuns: boolean) => {
      requestWorkflowLoad(workflowId, thenRuns);
      router.push("/workflows");
    },
    [requestWorkflowLoad, router],
  );

  const loadWorkflow = useCallback(
    (schedule: WorkflowSchedule, thenRuns: boolean) => {
      const alreadyLoaded = builderWorkflowId === schedule.workflow_id;
      // Show Run for the already-loaded workflow: just switch views — the runs
      // page never touches the canvas, so unsaved edits are safe.
      if (thenRuns && alreadyLoaded) {
        router.push("/workflows/runs");
        return;
      }
      if (alreadyLoaded && !builderIsDirty) {
        router.push(thenRuns ? "/workflows/runs" : "/workflows");
        return;
      }
      if (builderIsDirty) {
        setPendingNav({
          workflowId: schedule.workflow_id,
          workflowName: schedule.workflow_name ?? "the workflow",
          thenRuns,
        });
        return;
      }
      goToBuilder(schedule.workflow_id, thenRuns);
    },
    [builderWorkflowId, builderIsDirty, goToBuilder, router],
  );

  const openCreate = useCallback(() => {
    setEditing(null);
    setEditorOpen(true);
  }, []);

  const openEdit = useCallback((schedule: WorkflowSchedule) => {
    setEditing(schedule);
    setEditorOpen(true);
  }, []);

  const toggleEnabled = useCallback(
    (schedule: WorkflowSchedule, enabled: boolean) => {
      updateSchedule.mutate({ id: schedule.id, data: { enabled } });
    },
    [updateSchedule],
  );

  const rows = schedules ?? [];
  const reportRows = reportSchedules.data ?? [];
  const isEmpty = rows.length === 0 && reportRows.length === 0;

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <CalendarClock className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-3xl font-bold text-foreground">Schedules</h1>
              <p className="mt-1 text-muted-foreground">
                Run workflows and generate reports on a timer.
              </p>
            </div>
          </div>
          <div className="flex gap-2">
            {canWriteReports && canReadReports ? (
              <Button onClick={reports.openCreate} type="button" variant="outline">
                <Plus className="size-4" />
                New report schedule
              </Button>
            ) : null}
            {canWorkflows ? (
              <Button onClick={openCreate} type="button">
                <Plus className="size-4" />
                New schedule
              </Button>
            ) : null}
          </div>
        </div>

        <Tabs onValueChange={(value) => setView(value as ScheduleView)} value={view}>
          <TabsList>
            <TabsTrigger value="list">List</TabsTrigger>
            <TabsTrigger value="calendar">Calendar</TabsTrigger>
          </TabsList>
        </Tabs>

        {view === "calendar" ? (
          <div className="h-[44rem] rounded-xl border bg-card p-4 shadow-sm">
            <ScheduleCalendar />
          </div>
        ) : isLoading ? (
          <div className="flex items-center justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" aria-hidden />
          </div>
        ) : error && isEmpty ? (
          <p className="text-sm text-destructive">{error.message}</p>
        ) : isEmpty ? (
          <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed py-16 text-center text-muted-foreground">
            <CalendarClock className="size-10 opacity-30" aria-hidden />
            <p className="text-sm">No schedules yet.</p>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Target</TableHead>
                  <TableHead>Timer</TableHead>
                  <TableHead>Parameters / delivery</TableHead>
                  <TableHead>Last run</TableHead>
                  <TableHead className="text-right">Enabled</TableHead>
                  <TableHead className="w-32" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((schedule) => (
                  <TableRow key={schedule.id}>
                    <TableCell className="font-medium">
                      {schedule.name || "Schedule"}
                    </TableCell>
                    <TableCell>
                      <Badge variant="secondary">Workflow</Badge>
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline">
                        {schedule.workflow_name ?? `#${schedule.workflow_id}`}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {describeTiming(schedule)}
                    </TableCell>
                    <TableCell className="max-w-[220px] truncate text-muted-foreground">
                      {describeParams(schedule)}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {schedule.last_triggered_at
                        ? schedule.last_triggered_at.replace("T", " ").slice(0, 16)
                        : "Never"}
                    </TableCell>
                    <TableCell className="text-right">
                      <Switch
                        checked={schedule.enabled}
                        onCheckedChange={(checked) => toggleEnabled(schedule, checked)}
                        aria-label={`Toggle ${schedule.name || "schedule"}`}
                      />
                    </TableCell>
                    <TableCell>
                      <div className="flex justify-end gap-1">
                        <Button
                          aria-label="Load workflow in builder"
                          title="Load workflow"
                          size="icon"
                          type="button"
                          variant="ghost"
                          onClick={() => loadWorkflow(schedule, false)}
                        >
                          <FolderOpen className="size-4" />
                        </Button>
                        <Button
                          aria-label="Show runs for this workflow"
                          title="Show runs"
                          size="icon"
                          type="button"
                          variant="ghost"
                          onClick={() => loadWorkflow(schedule, true)}
                        >
                          <PlayCircle className="size-4" />
                        </Button>
                        <Button
                          aria-label="Run now"
                          title="Run now"
                          size="icon"
                          type="button"
                          variant="ghost"
                          disabled={runNow.isPending}
                          onClick={() => setPendingRun(schedule)}
                        >
                          <Play className="size-4" />
                        </Button>
                        <Button
                          aria-label="Edit schedule"
                          size="icon"
                          type="button"
                          variant="ghost"
                          onClick={() => openEdit(schedule)}
                        >
                          <Pencil className="size-4" />
                        </Button>
                        <Button
                          aria-label="Delete schedule"
                          size="icon"
                          type="button"
                          variant="ghost"
                          onClick={() => setPendingDelete(schedule)}
                        >
                          <Trash2 className="size-4 text-destructive" />
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
                {reportRows.map((schedule) => (
                  <ReportScheduleRow
                    key={`report-${schedule.id}`}
                    schedule={schedule}
                    canWrite={canWriteReports}
                    runPending={reports.runPending}
                    onToggle={reports.toggle}
                    onHistory={reports.showHistory}
                    onRun={reports.askRun}
                    onEdit={reports.openEdit}
                    onDelete={reports.askDelete}
                  />
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>

      {editorOpen ? (
        <ScheduleEditorDialog
          key={editing?.id ?? "new"}
          onOpenChange={setEditorOpen}
          schedule={editing}
        />
      ) : null}

      <ReportScheduleDialogs actions={reports} />

      <Dialog
        open={pendingDelete != null}
        onOpenChange={(next) => !next && setPendingDelete(null)}
      >
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Delete schedule?</DialogTitle>
            <DialogDescription>
              This removes the timer for{" "}
              <span className="font-mono">{pendingDelete?.name || "this schedule"}</span>.
              The workflow itself is not deleted.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={deleteSchedule.isPending}
              onClick={() => {
                if (!pendingDelete) return;
                deleteSchedule.mutate(pendingDelete.id, {
                  onSuccess: () => setPendingDelete(null),
                });
              }}
            >
              {deleteSchedule.isPending ? "Deleting…" : "Delete"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog
        open={pendingRun != null}
        // Once confirmed the request is in flight and cannot be recalled, so the dialog stays
        // until it settles instead of offering a Cancel that does not cancel.
        onOpenChange={(next) => !next && !runNow.isPending && setPendingRun(null)}
      >
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Run now?</DialogTitle>
            <DialogDescription>
              This starts{" "}
              <span className="font-medium">{pendingRun?.workflow_name ?? "the workflow"}</span>{" "}
              immediately with the inputs of{" "}
              <span className="font-mono">{pendingRun?.name || "this schedule"}</span>. The
              schedule itself is not changed.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={runNow.isPending}
              onClick={() => setPendingRun(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              disabled={runNow.isPending}
              onClick={() => {
                if (!pendingRun) return;
                runNow.mutate(
                  { id: pendingRun.id, workflowId: pendingRun.workflow_id },
                  { onSettled: () => setPendingRun(null) },
                );
              }}
            >
              {runNow.isPending ? "Starting…" : "Run now"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={pendingNav != null} onOpenChange={(next) => !next && setPendingNav(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Discard unsaved changes?</DialogTitle>
            <DialogDescription>
              The workflow builder has unsaved changes. Loading{" "}
              <span className="font-medium">{pendingNav?.workflowName}</span> will discard
              them.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setPendingNav(null)}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={() => {
                if (!pendingNav) return;
                goToBuilder(pendingNav.workflowId, pendingNav.thenRuns);
                setPendingNav(null);
              }}
            >
              Discard &amp; load
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
