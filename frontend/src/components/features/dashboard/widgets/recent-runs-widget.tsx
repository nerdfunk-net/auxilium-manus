"use client";

import { History, Loader2 } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { WidgetComponentProps } from "@/components/features/dashboard/types/dashboard";
import type { DashboardRunItem } from "@/components/features/dashboard/types/dashboard-api";
import { RunStatusIcon, formatTime } from "@/components/features/workflows/components/run-status-icon";
import { DiscardWorkflowChangesDialog } from "@/components/features/workflows/dialogs/discard-workflow-changes-dialog";
import { useOpenWorkflow } from "@/components/features/workflows/hooks/use-open-workflow";
import type { WorkflowRunStatus } from "@/components/features/workflows/types/workflow-runs";
import { useDashboardRecentRunsQuery } from "@/hooks/queries/use-dashboard-recent-runs-query";

const RUN_COUNTS: readonly number[] = [10, 25, 50, 100];
const DEFAULT_RUN_COUNT = 10;
const EMPTY_RUNS: DashboardRunItem[] = [];

const KNOWN_STATUSES: readonly WorkflowRunStatus[] = [
  "pending",
  "running",
  "paused",
  "success",
  "failed",
  "cancelled",
];

function toRunStatus(status: string): WorkflowRunStatus {
  return (KNOWN_STATUSES as readonly string[]).includes(status)
    ? (status as WorkflowRunStatus)
    : "pending";
}

function parseRunCount(value: unknown): number {
  return typeof value === "number" && RUN_COUNTS.includes(value) ? value : DEFAULT_RUN_COUNT;
}

interface RunRowProps {
  run: DashboardRunItem;
  onOpen: (run: DashboardRunItem) => void;
}

function RunRow({ run, onOpen }: RunRowProps) {
  const label = `Open runs of ${run.workflow_name}`;

  return (
    <li className="flex items-center justify-between gap-3 px-2 py-2.5 text-sm transition-colors hover:bg-muted/50">
      <div className="flex min-w-0 items-center gap-2">
        <RunStatusIcon status={toRunStatus(run.status)} />
        <div className="min-w-0">
          <p className="truncate font-medium">{run.workflow_name}</p>
          <p className="truncate text-xs text-muted-foreground">
            {run.triggered_by_username ?? "—"} · {formatTime(run.created_at)}
          </p>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <Badge variant="outline">{run.trigger_type}</Badge>
        <Button
          aria-label={label}
          className="size-7"
          onClick={() => onOpen(run)}
          size="icon"
          title={label}
          type="button"
          variant="ghost"
        >
          <History className="size-4" />
        </Button>
      </div>
    </li>
  );
}

export function RecentRunsWidget({ settings, onSettingsChange }: WidgetComponentProps) {
  // Local pick so the list follows at once instead of waiting on the layout save.
  const [pickedCount, setPickedCount] = useState<number | null>(null);
  const runCount = pickedCount ?? parseRunCount(settings?.runCount);
  const { data, isLoading, error } = useDashboardRecentRunsQuery(runCount);
  const navigation = useOpenWorkflow();

  const handleCountChange = (value: string) => {
    const next = parseRunCount(Number(value));
    setPickedCount(next);
    onSettingsChange?.({ runCount: next });
  };

  const openRuns = (run: DashboardRunItem) => {
    navigation.openWorkflow({
      workflowId: run.workflow_id,
      workflowName: run.workflow_name,
      thenRuns: true,
    });
  };

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }

  if (error) {
    return (
      <p className="text-sm text-destructive">
        Failed to load recent runs: {error.message}
      </p>
    );
  }

  const runs = data?.runs ?? EMPTY_RUNS;

  if (runs.length === 0) {
    return <p className="text-sm text-muted-foreground">No runs yet.</p>;
  }

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex items-center justify-end gap-2 text-xs text-muted-foreground">
        Show last
        <Select onValueChange={handleCountChange} value={String(runCount)}>
          <SelectTrigger aria-label="Number of runs" className="h-7 w-20 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {RUN_COUNTS.map((count) => (
              <SelectItem key={count} value={String(count)}>
                {count}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        runs
      </div>
      <ul className="min-h-0 flex-1 divide-y divide-border/60 overflow-y-auto">
        {runs.map((run) => (
          <RunRow key={run.run_id} onOpen={openRuns} run={run} />
        ))}
      </ul>
      <DiscardWorkflowChangesDialog navigation={navigation} />
    </div>
  );
}
