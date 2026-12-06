import { describe, expect, it } from "vitest";

import { percentDelta, pointsDelta } from "@/components/features/dashboard/components/kpi-tile";

describe("percentDelta", () => {
  it("rounds the relative change and marks it good when up is good", () => {
    expect(percentDelta(106, 100, true)).toEqual({ text: "+6%", direction: "up", trend: "good" });
  });

  it("marks an increase bad when up is bad (failed runs)", () => {
    expect(percentDelta(12, 10, false)).toEqual({ text: "+20%", direction: "up", trend: "bad" });
    expect(percentDelta(5, 10, false)).toEqual({ text: "-50%", direction: "down", trend: "good" });
  });

  it("is neutral when nothing changed", () => {
    expect(percentDelta(10, 10, true)).toEqual({ text: "0%", direction: "flat", trend: "neutral" });
  });

  it("has no percentage without a previous value", () => {
    expect(percentDelta(0, 0, true)).toBeNull();
    expect(percentDelta(4, 0, true)).toEqual({ text: "new", direction: "up", trend: "neutral" });
  });
});

describe("pointsDelta", () => {
  it("reports rate changes in points", () => {
    expect(pointsDelta(92, 95)).toEqual({ text: "-3 pts", direction: "down", trend: "bad" });
    expect(pointsDelta(95.2, 95)).toEqual({ text: "0 pts", direction: "flat", trend: "neutral" });
  });
});
