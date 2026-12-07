"use client";

import { Loader2 } from "lucide-react";
import { useMemo } from "react";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";

import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
} from "@/components/ui/chart";
import {
  RunsChartControls,
  parseGranularity,
  parseRange,
} from "@/components/features/dashboard/components/runs-chart-controls";
import type { WidgetComponentProps } from "@/components/features/dashboard/types/dashboard";
import {
  buildChartConfig,
  buildChartRows,
  seriesKey,
  totalRuns,
} from "@/components/features/dashboard/widgets/runs-over-time-utils";
import { useDashboardRunsTimeseriesQuery } from "@/hooks/queries/use-dashboard-runs-timeseries-query";

export function RunsOverTimeWidget({ settings, onSettingsChange }: WidgetComponentProps) {
  const granularity = parseGranularity(settings?.granularity);
  const range = parseRange(settings?.range);
  const { data, isLoading, error } = useDashboardRunsTimeseriesQuery(granularity, range);

  const config = useMemo(() => buildChartConfig(data?.workflows ?? []), [data]);
  const rows = useMemo(() => (data ? buildChartRows(data) : []), [data]);

  return (
    <div className="flex h-full flex-col gap-3">
      <RunsChartControls
        granularity={granularity}
        onGranularityChange={(value) => onSettingsChange?.({ granularity: value })}
        onRangeChange={(value) => onSettingsChange?.({ range: value })}
        range={range}
      />

      {isLoading ? (
        <div className="flex flex-1 items-center justify-center text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : error ? (
        <p className="text-sm text-destructive">Failed to load runs: {error.message}</p>
      ) : !data || totalRuns(data) === 0 ? (
        <p className="text-sm text-muted-foreground">No runs in this time range.</p>
      ) : (
        <ChartContainer className="min-h-0 flex-1 w-full" config={config}>
          <BarChart data={rows} margin={{ left: 0, right: 8, top: 8 }}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} />
            <XAxis axisLine={false} dataKey="label" minTickGap={16} tickLine={false} />
            <YAxis allowDecimals={false} axisLine={false} tickLine={false} width={28} />
            <ChartTooltip content={<ChartTooltipContent />} />
            <ChartLegend content={<ChartLegendContent />} />
            {data.workflows.map((workflow) => (
              <Bar
                dataKey={seriesKey(workflow.workflow_id)}
                fill={`var(--color-${seriesKey(workflow.workflow_id)})`}
                key={workflow.workflow_id}
                stackId="runs"
              />
            ))}
          </BarChart>
        </ChartContainer>
      )}
    </div>
  );
}
