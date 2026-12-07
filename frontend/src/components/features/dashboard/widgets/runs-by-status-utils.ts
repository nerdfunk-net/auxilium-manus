import type {
  DashboardRunsStatusTimeseriesResponse,
  RunsStatusSeries,
} from "@/components/features/dashboard/types/dashboard-api";
import { formatBucketLabel } from "@/components/features/dashboard/widgets/runs-over-time-utils";
import type { ChartConfig } from "@/components/ui/chart";

/** Stack order, bottom to top: the outcome you care about most sits on the baseline. */
export const STATUS_SERIES: readonly RunsStatusSeries[] = [
  "success",
  "failed",
  "cancelled",
  "active",
];

export const STATUS_CHART_CONFIG: ChartConfig = {
  success: { label: "Succeeded", color: "var(--chart-2)" },
  failed: { label: "Failed", color: "var(--chart-6)" },
  cancelled: { label: "Cancelled", color: "var(--chart-8)" },
  active: { label: "Running", color: "var(--chart-1)" },
};

export interface StatusChartRow {
  start: string;
  label: string;
  success: number;
  failed: number;
  cancelled: number;
  active: number;
}

export function buildStatusRows(data: DashboardRunsStatusTimeseriesResponse): StatusChartRow[] {
  return data.buckets.map((bucket) => ({
    start: bucket.bucket_start,
    label: formatBucketLabel(bucket.bucket_start, data.granularity),
    success: bucket.counts.success ?? 0,
    failed: bucket.counts.failed ?? 0,
    cancelled: bucket.counts.cancelled ?? 0,
    active: bucket.counts.active ?? 0,
  }));
}

export function totalStatusRuns(data: DashboardRunsStatusTimeseriesResponse): number {
  return data.buckets.reduce(
    (sum, bucket) => sum + STATUS_SERIES.reduce((inner, key) => inner + (bucket.counts[key] ?? 0), 0),
    0,
  );
}
