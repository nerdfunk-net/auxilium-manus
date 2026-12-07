"use client";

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

export function parseGranularity(value: unknown): RunsGranularity {
  return GRANULARITIES.some((g) => g.value === value) ? (value as RunsGranularity) : "day";
}

export function parseRange(value: unknown): RunsRange {
  return RANGES.some((r) => r.value === value) ? (value as RunsRange) : "30d";
}

interface RunsChartControlsProps {
  granularity: RunsGranularity;
  range: RunsRange;
  onGranularityChange: (value: RunsGranularity) => void;
  onRangeChange: (value: RunsRange) => void;
}

/** The x-axis settings of the run charts: bucket size and how far back to look. */
export function RunsChartControls({
  granularity,
  range,
  onGranularityChange,
  onRangeChange,
}: RunsChartControlsProps) {
  return (
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2">
      <Tabs onValueChange={(value) => onGranularityChange(parseGranularity(value))} value={granularity}>
        <TabsList>
          {GRANULARITIES.map((g) => (
            <TabsTrigger key={g.value} value={g.value}>
              {g.label}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
      <Select onValueChange={(value) => onRangeChange(parseRange(value))} value={range}>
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
  );
}
