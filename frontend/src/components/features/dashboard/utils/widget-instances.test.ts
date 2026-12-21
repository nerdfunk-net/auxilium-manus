import { describe, expect, it } from "vitest";

import {
  addInstanceToLayout,
  baseWidgetId,
  countInstances,
  isRenderableInstance,
  nextInstanceId,
  removeInstanceFromLayout,
} from "@/components/features/dashboard/utils/widget-instances";
import type { DashboardLayoutDoc } from "@/components/features/dashboard/types/dashboard";

const EMPTY: DashboardLayoutDoc = { version: 1, layouts: { lg: [], md: [] } };

describe("baseWidgetId", () => {
  it("returns plain and numbered instance ids as their card id", () => {
    expect(baseWidgetId("device-data")).toBe("device-data");
    expect(baseWidgetId("device-data#2")).toBe("device-data");
  });
  it("returns null for an unknown card", () => {
    expect(baseWidgetId("nope")).toBeNull();
    expect(baseWidgetId("nope#2")).toBeNull();
  });
});

describe("nextInstanceId", () => {
  it("uses the plain id while it is free", () => {
    expect(nextInstanceId("device-data", ["report-data"])).toBe("device-data");
  });
  it("numbers further instances after the highest one", () => {
    expect(nextInstanceId("device-data", ["device-data"])).toBe("device-data#2");
    expect(nextInstanceId("device-data", ["device-data", "device-data#2", "device-data#5"])).toBe(
      "device-data#6",
    );
  });
  it("does not mistake another card for an instance", () => {
    expect(nextInstanceId("report-data", ["device-data#7"])).toBe("report-data");
  });
  it("fills the plain id again when the first instance was removed", () => {
    expect(nextInstanceId("device-data", ["device-data#2"])).toBe("device-data");
  });
});

describe("job statistics", () => {
  it("allows several instances, each with its own saved workflow", () => {
    const first = addInstanceToLayout(EMPTY, "job-statistics");
    const second = addInstanceToLayout(first, "job-statistics");
    expect(second.layouts.lg?.map((i) => i.i)).toEqual(["job-statistics", "job-statistics#2"]);
    expect(second.widgetSettings?.["job-statistics#2"]).toEqual({ title: "Job Statistics 2" });
  });
});

describe("countInstances", () => {
  it("counts only the instances of one card", () => {
    expect(countInstances("device-data", ["device-data", "device-data#2", "report-data"])).toBe(2);
  });
});

describe("addInstanceToLayout / removeInstanceFromLayout", () => {
  it("adds a second instance with its own title and removes its settings with it", () => {
    const first = addInstanceToLayout(EMPTY, "device-data");
    const second = addInstanceToLayout(first, "device-data");
    expect(second.layouts.lg?.map((i) => i.i)).toEqual(["device-data", "device-data#2"]);
    expect(second.layouts.md?.map((i) => i.i)).toEqual(["device-data", "device-data#2"]);
    expect(second.widgetSettings?.["device-data#2"]).toEqual({ title: "Stored Data 2" });
    expect(second.widgetSettings?.["device-data"]).toBeUndefined();

    const withSettings: DashboardLayoutDoc = {
      ...second,
      widgetSettings: { ...second.widgetSettings, "device-data": { storageKey: "a" } },
    };
    const removed = removeInstanceFromLayout(withSettings, "device-data#2");
    expect(removed.layouts.lg?.map((i) => i.i)).toEqual(["device-data"]);
    expect(removed.widgetSettings?.["device-data#2"]).toBeUndefined();
    expect(removed.widgetSettings?.["device-data"]).toEqual({ storageKey: "a" });
  });
});

describe("single-instance cards", () => {
  it("is not added twice and its #n copy is not rendered", () => {
    const once = addInstanceToLayout(EMPTY, "kpi-runs");
    expect(addInstanceToLayout(once, "kpi-runs")).toBe(once);
    expect(isRenderableInstance("kpi-runs")).toBe(true);
    expect(isRenderableInstance("kpi-runs#2")).toBe(false);
    expect(isRenderableInstance("device-data#2")).toBe(true);
    expect(isRenderableInstance("nope")).toBe(false);
  });
});
