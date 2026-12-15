import { describe, expect, it } from "vitest";

import type { ReportQuerySpec } from "@/components/features/reports/types/report-query";
import {
  defaultPresentation,
  parsePresentation,
  presentationOptions,
  parseReportDataSettings,
} from "@/components/features/dashboard/widgets/report-data-utils";

const QUERY: ReportQuerySpec = {
  source: "report_data",
  dataset: "checkmk_sync",
  scope: { kind: "latest" },
  filters: [],
  group_by: ["status"],
  metrics: [{ op: "count", alias: "devices" }],
  select: [],
  order_by: [],
  limit: 500,
};

describe("parseReportDataSettings", () => {
  it("is unconfigured without a usable query", () => {
    expect(parseReportDataSettings(undefined).query).toBeNull();
    expect(parseReportDataSettings({}).query).toBeNull();
    expect(parseReportDataSettings({ query: "x" }).query).toBeNull();
    expect(
      parseReportDataSettings({ query: { ...QUERY, dataset: "" } }).query,
    ).toBeNull();
    expect(
      parseReportDataSettings({ query: { ...QUERY, metrics: "count" } }).query,
    ).toBeNull();
    expect(
      parseReportDataSettings({ query: { ...QUERY, scope: { kind: "x" } } })
        .query,
    ).toBeNull();
    expect(
      parseReportDataSettings({ query: { ...QUERY, limit: "5" } }).query,
    ).toBeNull();
    expect(parseReportDataSettings({ query: null }).query).toBeNull();
    expect(
      parseReportDataSettings({ query: { ...QUERY, metrics: [null] } }).query,
    ).toBeNull();
    expect(
      parseReportDataSettings({ query: { ...QUERY, filters: [null] } }).query,
    ).toBeNull();
    for (const limit of [Number.NaN, Infinity, 0, 1.5, 5001]) {
      expect(parseReportDataSettings({ query: { ...QUERY, limit } }).query).toBeNull();
    }
  });

  it("keeps a well-formed query", () => {
    expect(parseReportDataSettings({ query: QUERY }).query).toEqual(QUERY);
    const history = { ...QUERY, scope: { kind: "history", bucket: "day" } };
    expect(parseReportDataSettings({ query: history }).query).toEqual(history);
  });

  it("falls back to a presentation derived from the query", () => {
    expect(parseReportDataSettings({ query: QUERY }).presentation).toBe("bar");
    expect(
      parseReportDataSettings({ query: QUERY, presentation: "nope" })
        .presentation,
    ).toBe("bar");
    expect(
      parseReportDataSettings({ query: QUERY, presentation: "line" })
        .presentation,
    ).toBe("line");
  });
});

describe("parsePresentation", () => {
  it("accepts only known presentations", () => {
    expect(parsePresentation("number")).toBe("number");
    expect(parsePresentation("pie")).toBeNull();
    expect(parsePresentation(3)).toBeNull();
  });
});

describe("defaultPresentation", () => {
  it("picks a presentation that fits the query shape", () => {
    expect(defaultPresentation({ ...QUERY, group_by: [] })).toBe("number");
    expect(defaultPresentation(QUERY)).toBe("bar");
    expect(defaultPresentation({ ...QUERY, group_by: ["time_bucket"] })).toBe(
      "line",
    );
    expect(defaultPresentation({ ...QUERY, metrics: [], group_by: [] })).toBe(
      "table",
    );
  });
});

describe("defaultPresentation", () => {
  it("draws a chart only for one group field", () => {
    expect(defaultPresentation({ ...QUERY, group_by: ["time_bucket"] })).toBe("line");
    expect(defaultPresentation({ ...QUERY, group_by: ["status"] })).toBe("bar");
  });

  it("uses a table for more than one group field", () => {
    expect(defaultPresentation({ ...QUERY, group_by: ["time_bucket", "status"] })).toBe("table");
    expect(defaultPresentation({ ...QUERY, group_by: ["location", "status"] })).toBe("table");
  });

  it("offers no chart for more than one group field", () => {
    const two = { ...QUERY, group_by: ["a", "b"] };
    expect(presentationOptions(two, ["table", "number", "bar", "line"])).toEqual(["table", "number"]);
  });
});
