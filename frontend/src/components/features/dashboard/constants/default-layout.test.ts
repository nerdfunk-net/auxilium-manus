import { describe, expect, it } from "vitest";

import { DEFAULT_LAYOUT } from "@/components/features/dashboard/constants/default-layout";
import type { DashboardLayoutItem } from "@/components/features/dashboard/types/dashboard";

const COLS = { lg: 10, md: 8, sm: 6, xs: 4, xxs: 2 } as const;
const EXPECTED_IDS = [
  "kpi-runs",
  "kpi-success-rate",
  "kpi-failed",
  "kpi-workflows",
  "kpi-schedules",
  "runs-over-time",
  "schedules",
  "recent-runs",
];

function overlaps(a: DashboardLayoutItem, b: DashboardLayoutItem): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

describe("DEFAULT_LAYOUT", () => {
  for (const [breakpoint, cols] of Object.entries(COLS)) {
    describe(breakpoint, () => {
      const items = DEFAULT_LAYOUT.layouts[breakpoint as keyof typeof COLS] ?? [];

      it("contains every default card exactly once", () => {
        expect(items.map((item) => item.i).toSorted()).toEqual(EXPECTED_IDS.toSorted());
      });

      it("fits the grid width", () => {
        for (const item of items) expect(item.x + item.w).toBeLessThanOrEqual(cols);
      });

      it("has no overlapping cards", () => {
        for (const [index, item] of items.entries()) {
          for (const other of items.slice(index + 1)) {
            expect(overlaps(item, other), `${item.i} overlaps ${other.i}`).toBe(false);
          }
        }
      });
    });
  }
});
