import { describe, expect, it } from "vitest";

import type { DashboardRunsStatusTimeseriesResponse } from "@/components/features/dashboard/types/dashboard-api";
import {
  STATUS_CHART_CONFIG,
  STATUS_SERIES,
  buildStatusRows,
  totalStatusRuns,
} from "@/components/features/dashboard/widgets/runs-by-status-utils";

const RESPONSE: DashboardRunsStatusTimeseriesResponse = {
  granularity: "day",
  range: "7d",
  range_start: "2030-03-08T00:00:00Z",
  range_end: "2030-03-09T10:00:00Z",
  buckets: [
    {
      bucket_start: "2030-03-08T00:00:00Z",
      counts: { success: 5, failed: 1, cancelled: 0, active: 2 },
    },
    {
      bucket_start: "2030-03-09T00:00:00Z",
      counts: { success: 0, failed: 0, cancelled: 0, active: 0 },
    },
  ],
};

describe("buildStatusRows", () => {
  it("flattens each bucket into one chart row with a readable label", () => {
    const rows = buildStatusRows(RESPONSE);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toEqual({
      start: "2030-03-08T00:00:00Z",
      label: "8 Mar",
      success: 5,
      failed: 1,
      cancelled: 0,
      active: 2,
    });
  });
});

describe("totalStatusRuns", () => {
  it("sums every outcome in every bucket", () => {
    expect(totalStatusRuns(RESPONSE)).toBe(8);
    expect(totalStatusRuns({ ...RESPONSE, buckets: [] })).toBe(0);
  });
});

describe("STATUS_CHART_CONFIG", () => {
  it("has a colour and label for every series", () => {
    for (const key of STATUS_SERIES) {
      expect(STATUS_CHART_CONFIG[key]?.label).toBeTruthy();
      expect(STATUS_CHART_CONFIG[key]?.color).toMatch(/^var\(--chart-\d\)$/);
    }
  });
});
