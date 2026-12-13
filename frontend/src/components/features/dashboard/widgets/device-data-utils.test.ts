import { describe, expect, it } from "vitest";

import type { DashboardDeviceDataResponse } from "@/components/features/dashboard/types/dashboard-api";
import {
  buildDonutSlices,
  describeResult,
  formatNumber,
  parseDeviceDataSettings,
  totalOfGroups,
} from "@/components/features/dashboard/widgets/device-data-utils";

const BASE: DashboardDeviceDataResponse = {
  mode: "count_by_value",
  storage_key: "k",
  attribute_path: "a.b",
  total_records: 4,
  matched: null,
  skipped: 0,
  groups: [],
  number: null,
  value: null,
  device_name: null,
  updated_at: null,
  truncated: false,
};

describe("parseDeviceDataSettings", () => {
  it("falls back for missing or wrong-typed settings", () => {
    expect(parseDeviceDataSettings(undefined)).toEqual({
      storageKey: "",
      mode: "count_by_value",
      attributePath: "",
      matchValue: "",
      deviceName: "",
    });
    expect(
      parseDeviceDataSettings({
        mode: "nope",
        storageKey: 5,
        attributePath: " x ",
      }),
    ).toMatchObject({
      mode: "count_by_value",
      storageKey: "",
      attributePath: "x",
    });
  });

  it("keeps valid values", () => {
    expect(
      parseDeviceDataSettings({
        storageKey: "k",
        mode: "sum",
        attributePath: "a",
        matchValue: "ok",
      }),
    ).toMatchObject({
      storageKey: "k",
      mode: "sum",
      attributePath: "a",
      matchValue: "ok",
    });
  });
});

describe("formatNumber", () => {
  it("groups integers and rounds decimals", () => {
    expect(formatNumber(1200)).toBe((1200).toLocaleString());
    expect(formatNumber(2.456)).toBe((2.46).toLocaleString());
  });
});

describe("donut", () => {
  const groups = [
    { value: "ok", count: 3, other: false },
    { value: "crit", count: 1, other: false },
    { value: "Other", count: 2, other: true },
  ];

  it("colours groups and keeps Other neutral", () => {
    expect(buildDonutSlices(groups).map((slice) => slice.fill)).toEqual([
      "var(--chart-1)",
      "var(--chart-2)",
      "var(--chart-8)",
    ]);
  });

  it("tells a stored value called Other from the folded bucket", () => {
    const slices = buildDonutSlices([
      { value: "Other", count: 4, other: false },
      { value: "Other", count: 2, other: true },
    ]);
    expect(slices.map((slice) => slice.id)).toEqual(["value-0", "other"]);
    expect(slices.map((slice) => slice.fill)).toEqual([
      "var(--chart-1)",
      "var(--chart-8)",
    ]);
  });

  it("totals the counts", () => {
    expect(totalOfGroups(groups)).toBe(6);
  });
});

describe("describeResult", () => {
  const params = parseDeviceDataSettings({
    storageKey: "k",
    attributePath: "a.b",
    matchValue: "ok",
  });

  it("names the filter, skipped and cap", () => {
    const text = describeResult(params, {
      ...BASE,
      matched: 2,
      skipped: 1,
      truncated: true,
    });
    expect(text).toContain("devices where a.b = ok");
    expect(text).toContain("1 without a usable value");
    expect(text).toContain("partial");
  });

  it("names the device or the latest record in value mode", () => {
    const named = parseDeviceDataSettings({
      storageKey: "k",
      mode: "value",
      attributePath: "a.b",
      deviceName: "sw1",
    });
    expect(describeResult(named, { ...BASE, mode: "value" })).toBe(
      "a.b of sw1",
    );
    const latest = parseDeviceDataSettings({
      storageKey: "k",
      mode: "value",
      attributePath: "a.b",
    });
    expect(describeResult(latest, { ...BASE, mode: "value" })).toBe(
      "a.b, most recently stored",
    );
  });

  it("describes numeric modes", () => {
    expect(describeResult(params, { ...BASE, mode: "avg", matched: 3 })).toBe(
      "avg of a.b over 3 devices",
    );
  });
});
