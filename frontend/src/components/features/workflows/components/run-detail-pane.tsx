"use client";

import { useCallback, useMemo, useState } from "react";
import { Ban, ChevronDown, ChevronRight, ExternalLink, Loader2, Play } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useWorkflowRunEventsQuery } from "@/hooks/queries/use-workflow-run-events-query";
import { useWorkflowRunQuery } from "@/hooks/queries/use-workflow-run-query";
import { useCancelRunMutation } from "@/hooks/queries/use-workflow-run-mutations";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";
import { RunStatusIcon, formatDateTime } from "./run-status-icon";
import { ApprovalBanner, FanOutBanner } from "./run-banners";
import { DeviceGroupsPanel } from "./device-groups-panel";
import { StepErrorAlert } from "./step-error-alert";
import { StepResultRow } from "./step-result-row";
import { StepLogsModal } from "./step-logs-modal";
import { RunEnginePanel } from "./run-engine-panel";
import { eventsForStep, latestEventsByStep } from "../utils/run-events";
import { detectRunFanOut } from "../utils/step-result-status";
import type { WorkflowRunEvent, WorkflowStepResult } from "../types/workflow-runs";

const ACTIVE_RUN_STATUSES = new Set(["pending", "running", "paused"]);
const NO_RUN_EVENTS: readonly WorkflowRunEvent[] = [];

interface RunDetailPaneProps {
  runId: number | null;
  workflowId: number | null;
  onFocusCanvas?: (nodeId: string) => void;
}

export function RunDetailPane({ runId, workflowId, onFocusCanvas }: RunDetailPaneProps) {
  const [logsStep, setLogsStep] = useState<WorkflowStepResult | null>(null);
  const [expandedStepId, setExpandedStepId] = useState<number | null>(null);
  const [engineOpen, setEngineOpen] = useState(false);

  const { data, isLoading } = useWorkflowRunQuery(runId);
  const cancelRun = useCancelRunMutation(workflowId);
  const user = useAuthStore((state) => state.user);
  const runIsActive = data ? ACTIVE_RUN_STATUSES.has(data.status) : true;
  const { data: eventsState } = useWorkflowRunEventsQuery(runId, runIsActive);
  const runEvents = eventsState?.events ?? NO_RUN_EVENTS;
  const latestEventByStep = useMemo(() => latestEventsByStep(runEvents), [runEvents]);
  const logsStepEvents = useMemo(
    () => (logsStep ? eventsForStep(runEvents, logsStep.step_node_id) : NO_RUN_EVENTS),
    [runEvents, logsStep],
  );

  const fanOutInfo = useMemo(() => (data ? detectRunFanOut(data.step_results) : null), [data]);

  const toggleStep = useCallback((stepId: number) => {
    setExpandedStepId((current) => (current === stepId ? null : stepId));
  }, []);

  if (runId == null) {
    return (
      <div className="flex h-full items-center justify-center text-center text-muted-foreground">
        <div>
          <Play className="mx-auto mb-2 size-8 opacity-30" />
          <p className="text-sm">Select a run to view its details.</p>
        </div>
      </div>
    );
  }

  if (isLoading || !data) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 className="size-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  // Only the person who started a run controls it; an administrator may also cancel (S2-03).
  // The backend 403 is the real check; a run without a triggering user is left to it.
  const isRunOwner = data.triggered_by_id == null || data.triggered_by_id === user?.id;
  const isAdmin = user?.roles.includes("admin") ?? false;
  const canViewEngine = hasPermission(user, "hatchet_settings", "read");
  const canCancel =
    (data.status === "pending" || data.status === "running" || data.status === "paused") &&
    (isRunOwner || isAdmin);

  return (
    <>
      <div className="flex items-start justify-between gap-3 border-b bg-background px-6 py-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <RunStatusIcon status={data.status} />
            <p className="text-sm font-semibold">Run #{data.id}</p>
            <span className="font-mono text-xs text-muted-foreground">{data.uuid}</span>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {data.triggered_by_username ?? "unknown"} · started {formatDateTime(data.created_at)}
            {data.finished_at ? ` · finished ${formatDateTime(data.finished_at)}` : ""}
            {data.parent_run_id ? ` · started by run #${data.parent_run_id}` : ""}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {data.hatchet_dashboard_url ? (
            <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" asChild>
              <a href={data.hatchet_dashboard_url} target="_blank" rel="noopener noreferrer">
                <ExternalLink className="size-3.5" />
                Open in Hatchet
              </a>
            </Button>
          ) : null}
          {canCancel ? (
            <Button
              variant="outline"
              size="sm"
              className="h-7 gap-1 text-xs"
              disabled={cancelRun.isPending}
              onClick={() => cancelRun.mutate(data.id)}
            >
              <Ban className="size-3.5" />
              Cancel
            </Button>
          ) : null}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {data.error_message ? (
          <div className="border-b px-4 py-3">
            <StepErrorAlert
              message={data.error_message}
              category={data.error_category}
              errorId={data.error_id}
            />
          </div>
        ) : null}
        {data.approval_state?.awaiting && isRunOwner ? (
          <ApprovalBanner approvalState={data.approval_state} runId={data.id} workflowId={workflowId} />
        ) : null}
        {canViewEngine ? (
          <div className="border-b">
            <button
              type="button"
              className="flex w-full items-center gap-1.5 px-6 py-2 text-left text-xs font-medium hover:bg-muted/50"
              aria-expanded={engineOpen}
              onClick={() => setEngineOpen((open) => !open)}
            >
              {engineOpen ? (
                <ChevronDown className="size-3.5" />
              ) : (
                <ChevronRight className="size-3.5" />
              )}
              Engine details
            </button>
            {engineOpen ? <RunEnginePanel runId={data.id} /> : null}
          </div>
        ) : null}
        {fanOutInfo ? <FanOutBanner info={fanOutInfo} /> : null}
        <DeviceGroupsPanel deviceGroups={data.device_groups} stepResults={data.step_results} />

        {data.step_results.length === 0 ? (
          <div className="px-6 py-4 text-xs text-muted-foreground">No step results yet.</div>
        ) : (
          <div className="divide-y">
            {data.step_results.map((step) => (
              <StepResultRow
                key={step.id}
                step={step}
                allSteps={data.step_results}
                runId={data.id}
                expanded={expandedStepId === step.id}
                onToggle={() => toggleStep(step.id)}
                onOpenModal={() => setLogsStep(step)}
                onFocusCanvas={onFocusCanvas}
                isFanOutRun={fanOutInfo !== null}
                deviceGroups={data.device_groups}
                latestEvent={latestEventByStep.get(step.step_node_id) ?? null}
              />
            ))}
          </div>
        )}
      </div>
      <StepLogsModal
        step={logsStep}
        runId={data.id}
        onClose={() => setLogsStep(null)}
        events={logsStepEvents}
      />
    </>
  );
}
