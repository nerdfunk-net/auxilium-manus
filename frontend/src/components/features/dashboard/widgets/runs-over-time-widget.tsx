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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type {
  RunsGranularity,
  RunsRange,
} from "@/components/features/dashboard/types/dashboard-api";
import type { WidgetComponentProps } from "@/components/features/dashboard/types/dashboard";
import {
  buildChartConfig,
  buildChartRows,
  seriesKey,
  totalRuns,
} from "@/components/features/dashboard/widgets/runs-over-time-utils";
import { useDashboardRunsTimeseriesQuery } from "@/hooks/queries/use-dashboard-runs-timeseries-query";

const GRANULARITIES: readonly { value: RunsGranularity; label: string }[] = [
  { value: "hour", label: "Hour" },
  { value: "day", label: "Day" },
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
];

const RANGES: readonly { value: RunsRange; label: string }[] = [
  { value: "24h", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "90d", label: "Last 90 days" },
];

function parseGranularity(value: unknown): RunsGranularity {
  return GRANULARITIES.some((g) => g.value === value) ? (value as RunsGranularity) : "day";
}

function parseRange(value: unknown): RunsRange {
  return RANGES.some((r) => r.value === value) ? (value as RunsRange) : "30d";
}

export function RunsOverTimeWidget({ settings, onSettingsChange }: WidgetComponentProps) {
  const granularity = parseGranularity(settings?.granularity);
  const range = parseRange(settings?.range);
  const { data, isLoading, error } = useDashboardRunsTimeseriesQuery(granularity, range);

  const config = useMemo(() => buildChartConfig(data?.workflows ?? []), [data]);
  const rows = useMemo(() => (data ? buildChartRows(data) : []), [data]);

  return (
    <div className="flex h-full flex-col gap-3">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2">
        <Tabs
          onValueChange={(value) => onSettingsChange?.({ granularity: value })}
          value={granularity}
        >
          <TabsList>
            {GRANULARITIES.map((g) => (
              <TabsTrigger key={g.value} value={g.value}>
                {g.label}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <Select onValueChange={(value) => onSettingsChange?.({ range: value })} value={range}>
          <SelectTrigger aria-label="Time range" className="h-8 w-40 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {RANGES.map((r) => (
              <SelectItem key={r.value} value={r.value}>
                {r.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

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
