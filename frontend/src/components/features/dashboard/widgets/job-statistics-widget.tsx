"use client";

import { Loader2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Label, Legend, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { WidgetComponentProps } from "@/components/features/dashboard/types/dashboard";
import type { JobStatisticsSummaryItem } from "@/components/features/dashboard/types/statistics-api";
import {
  isListed,
  parseSelectionKey,
  resolveSelection,
  selectionKey,
  selectionLabel,
  type JobStatisticsSelection,
} from "@/components/features/dashboard/widgets/job-statistics-utils";
import { useJobStatisticsJobsQuery } from "@/hooks/queries/use-job-statistics-jobs-query";
import { useJobStatisticsPieQuery } from "@/hooks/queries/use-job-statistics-pie-query";

const SUCCESS_COLOR = "var(--success-foreground)";
const FAILED_COLOR = "var(--error-foreground)";

const EMPTY_JOBS: JobStatisticsSummaryItem[] = [];

export function JobStatisticsWidget({ settings, onSettingsChange }: WidgetComponentProps) {
  const { data: jobsData, isLoading: jobsLoading, error: jobsError } = useJobStatisticsJobsQuery();

  // Local override lets a fresh pick feel instant instead of waiting on the
  // save round-trip; the saved selection wins again once it catches up.
  const [localSelection, setLocalSelection] = useState<JobStatisticsSelection | null>(null);

  const jobs = jobsData?.jobs ?? EMPTY_JOBS;
  // A local pick that is no longer listed (a refresh dropped the pair) gives way to the saved one.
  const activeLocal = localSelection && isListed(jobs, localSelection) ? localSelection : null;
  const selection = activeLocal ?? resolveSelection(jobs, settings);

  const handleSelectionChange = (key: string) => {
    const next = parseSelectionKey(key);
    if (!next) return;
    setLocalSelection(next);
    onSettingsChange?.({ workflowId: next.workflowId, statistic: next.statistic });
  };

  const {
    data: pieData,
    isLoading: pieLoading,
    error: pieError,
  } = useJobStatisticsPieQuery(selection?.workflowId ?? null, selection?.statistic ?? "");

  const chartData = useMemo(() => {
    if (!pieData) {
      return [];
    }
    return [
      { name: "Success", value: pieData.success_count, fill: SUCCESS_COLOR },
      { name: "Failed", value: pieData.failed_count, fill: FAILED_COLOR },
    ];
  }, [pieData]);

  if (jobsLoading) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }

  if (jobsError) {
    return (
      <p className="text-sm text-destructive">
        Failed to load job statistics: {jobsError.message}
      </p>
    );
  }

  if (jobs.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No recorded statistics yet — add a Collect Statistics step to a workflow.
      </p>
    );
  }

  return (
    <div className="flex h-full flex-col gap-2">
      {jobs.length > 1 ? (
        <Select
          value={selection ? selectionKey(selection) : undefined}
          onValueChange={handleSelectionChange}
        >
          <SelectTrigger className="h-8 shrink-0 text-xs">
            <SelectValue placeholder="Choose a job…" />
          </SelectTrigger>
          <SelectContent>
            {jobs.map((job) => (
              <SelectItem
                key={selectionKey({ workflowId: job.workflow_id, statistic: job.statistic })}
                value={selectionKey({ workflowId: job.workflow_id, statistic: job.statistic })}
              >
                {selectionLabel(job)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : null}

      {pieLoading ? (
        <div className="flex flex-1 items-center justify-center text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : pieError ? (
        <p className="text-sm text-destructive">
          Failed to load job statistics: {pieError.message}
        </p>
      ) : pieData ? (
        <>
          <div className="min-h-0 flex-1">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={chartData}
                  dataKey="value"
                  nameKey="name"
                  cornerRadius={4}
                  innerRadius="62%"
                  outerRadius="85%"
                  paddingAngle={2}
                  stroke="none"
                >
                  <Label
                    content={({ viewBox }) => {
                      if (!viewBox || !("cx" in viewBox)) return null;
                      const { cx, cy } = viewBox;
                      return (
                        <text dominantBaseline="middle" textAnchor="middle" x={cx} y={cy}>
                          <tspan className="fill-foreground text-3xl font-semibold" x={cx}>
                            {pieData.total_count}
                          </tspan>
                          <tspan className="fill-muted-foreground text-xs" dy="1.8em" x={cx}>
                            devices
                          </tspan>
                        </text>
                      );
                    }}
                    position="center"
                  />
                </Pie>
                <Tooltip />
                <Legend />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <p className="shrink-0 text-xs text-muted-foreground">
            {pieData.total_count} devices — {pieData.success_count} success /{" "}
            {pieData.failed_count} failed (run #{pieData.run_id})
          </p>
        </>
      ) : null}
    </div>
  );
}
