import { describe, expect, it } from "vitest";

import type { DashboardRunsTimeseriesResponse } from "@/components/features/dashboard/types/dashboard-api";
import {
  buildChartConfig,
  buildChartRows,
  formatBucketLabel,
  totalRuns,
} from "@/components/features/dashboard/widgets/runs-over-time-utils";

const RESPONSE: DashboardRunsTimeseriesResponse = {
  granularity: "day",
  range: "7d",
  range_start: "2030-03-08T00:00:00Z",
  range_end: "2030-03-10T10:00:00Z",
  workflows: [
    { workflow_id: 9, workflow_name: "backup" },
    { workflow_id: 3, workflow_name: "audit" },
    { workflow_id: 0, workflow_name: "Other" },
  ],
  buckets: [
    { bucket_start: "2030-03-08T00:00:00Z", counts: { "9": 2 } },
    { bucket_start: "2030-03-09T00:00:00Z", counts: {} },
    { bucket_start: "2030-03-10T00:00:00Z", counts: { "3": 1, "0": 4 } },
  ],
};

describe("buildChartConfig", () => {
  it("colours named workflows by id order and Other with the last palette slot", () => {
    const config = buildChartConfig(RESPONSE.workflows);
    expect(config.w3).toEqual({ label: "audit", color: "var(--chart-1)" });
    expect(config.w9).toEqual({ label: "backup", color: "var(--chart-2)" });
    expect(config.w0).toEqual({ label: "Other", color: "var(--chart-8)" });
  });
});

describe("buildChartRows", () => {
  it("fills missing workflows with 0 so bars stack on a continuous axis", () => {
    const rows = buildChartRows(RESPONSE);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toMatchObject({ w9: 2, w3: 0, w0: 0, label: "8 Mar" });
    expect(rows[1]).toMatchObject({ w9: 0, w3: 0, w0: 0 });
    expect(rows[2]).toMatchObject({ w9: 0, w3: 1, w0: 4 });
  });
});

describe("totalRuns", () => {
  it("sums every bucket and series", () => {
    expect(totalRuns(RESPONSE)).toBe(7);
  });
});

describe("formatBucketLabel", () => {
  it("formats per granularity in UTC", () => {
    expect(formatBucketLabel("2030-03-08T23:00:00Z", "day")).toBe("8 Mar");
    expect(formatBucketLabel("2030-03-01T00:00:00Z", "month")).toBe("Mar 2030");
    expect(formatBucketLabel("2030-03-08T09:00:00Z", "hour")).toContain("09:00");
  });
});
