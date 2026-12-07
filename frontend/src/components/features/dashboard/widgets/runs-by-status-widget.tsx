"use client";

import { Loader2 } from "lucide-react";
import { useMemo } from "react";
import { Area, AreaChart, CartesianGrid, XAxis, YAxis } from "recharts";

import {
  RunsChartControls,
  parseGranularity,
  parseRange,
} from "@/components/features/dashboard/components/runs-chart-controls";
import type { WidgetComponentProps } from "@/components/features/dashboard/types/dashboard";
import {
  STATUS_CHART_CONFIG,
  STATUS_SERIES,
  buildStatusRows,
  totalStatusRuns,
} from "@/components/features/dashboard/widgets/runs-by-status-utils";
import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
} from "@/components/ui/chart";
import { useDashboardRunsStatusTimeseriesQuery } from "@/hooks/queries/use-dashboard-runs-status-timeseries-query";

export function RunsByStatusWidget({ settings, onSettingsChange }: WidgetComponentProps) {
  const granularity = parseGranularity(settings?.granularity);
  const range = parseRange(settings?.range);
  const { data, isLoading, error } = useDashboardRunsStatusTimeseriesQuery(granularity, range);

  const rows = useMemo(() => (data ? buildStatusRows(data) : []), [data]);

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
      ) : !data || totalStatusRuns(data) === 0 ? (
        <p className="text-sm text-muted-foreground">No runs in this time range.</p>
      ) : (
        <ChartContainer className="min-h-0 w-full flex-1" config={STATUS_CHART_CONFIG}>
          <AreaChart data={rows} margin={{ left: 0, right: 8, top: 8 }}>
            <defs>
              {STATUS_SERIES.map((key) => (
                <linearGradient id={`runs-status-${key}`} key={key} x1="0" x2="0" y1="0" y2="1">
                  <stop offset="5%" stopColor={`var(--color-${key})`} stopOpacity={0.55} />
                  <stop offset="95%" stopColor={`var(--color-${key})`} stopOpacity={0.05} />
                </linearGradient>
              ))}
            </defs>
            <CartesianGrid strokeDasharray="3 3" vertical={false} />
            <XAxis axisLine={false} dataKey="label" minTickGap={16} tickLine={false} />
            <YAxis allowDecimals={false} axisLine={false} tickLine={false} width={28} />
            <ChartTooltip content={<ChartTooltipContent />} />
            <ChartLegend content={<ChartLegendContent />} />
            {STATUS_SERIES.map((key) => (
              <Area
                dataKey={key}
                fill={`url(#runs-status-${key})`}
                key={key}
                stackId="status"
                stroke={`var(--color-${key})`}
                strokeWidth={2}
                type="monotone"
              />
            ))}
          </AreaChart>
        </ChartContainer>
      )}
    </div>
  );
}
