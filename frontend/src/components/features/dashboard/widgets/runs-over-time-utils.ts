import type {
  DashboardRunsTimeseriesResponse,
  DashboardRunsWorkflow,
  RunsGranularity,
} from "@/components/features/dashboard/types/dashboard-api";
import type { ChartConfig } from "@/components/ui/chart";

export const OTHER_SERIES_ID = 0;
const PALETTE_SIZE = 8;

export interface RunsChartRow {
  start: string;
  label: string;
  [seriesKey: string]: string | number;
}

export function seriesKey(workflowId: number): string {
  return `w${workflowId}`;
}

/**
 * One colour per workflow: named workflows take chart-1..7 in id order, the folded
 * "Other" series always gets chart-8. A workflow keeps its colour as long as the set
 * of workflows on screen does not change.
 */
export function buildChartConfig(workflows: readonly DashboardRunsWorkflow[]): ChartConfig {
  const named = workflows
    .filter((w) => w.workflow_id !== OTHER_SERIES_ID)
    .toSorted((a, b) => a.workflow_id - b.workflow_id);
  const config: ChartConfig = {};
  named.forEach((w, index) => {
    config[seriesKey(w.workflow_id)] = {
      label: w.workflow_name,
      color: `var(--chart-${(index % (PALETTE_SIZE - 1)) + 1})`,
    };
  });
  const other = workflows.find((w) => w.workflow_id === OTHER_SERIES_ID);
  if (other) {
    config[seriesKey(OTHER_SERIES_ID)] = {
      label: other.workflow_name,
      color: `var(--chart-${PALETTE_SIZE})`,
    };
  }
  return config;
}

const FORMATS: Record<RunsGranularity, Intl.DateTimeFormatOptions> = {
  hour: { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" },
  day: { day: "numeric", month: "short" },
  week: { day: "numeric", month: "short" },
  month: { month: "short", year: "numeric" },
};

/** Buckets are aligned to UTC, so labels are shown in UTC too. */
export function formatBucketLabel(iso: string, granularity: RunsGranularity): string {
  return new Intl.DateTimeFormat("en-GB", { ...FORMATS[granularity], timeZone: "UTC" }).format(
    new Date(iso),
  );
}

export function buildChartRows(data: DashboardRunsTimeseriesResponse): RunsChartRow[] {
  return data.buckets.map((bucket) => {
    const row: RunsChartRow = {
      start: bucket.bucket_start,
      label: formatBucketLabel(bucket.bucket_start, data.granularity),
    };
    for (const workflow of data.workflows) {
      row[seriesKey(workflow.workflow_id)] = bucket.counts[String(workflow.workflow_id)] ?? 0;
    }
    return row;
  });
}

export function totalRuns(data: DashboardRunsTimeseriesResponse): number {
  return data.buckets.reduce(
    (sum, bucket) => sum + Object.values(bucket.counts).reduce((a, b) => a + b, 0),
    0,
  );
}
