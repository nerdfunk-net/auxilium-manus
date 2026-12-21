import { describe, expect, it } from "vitest";

import type { JobStatisticsSummaryItem } from "@/components/features/dashboard/types/statistics-api";
import {
  isListed,
  parseSelectionKey,
  resolveSelection,
  selectionKey,
  selectionLabel,
} from "@/components/features/dashboard/widgets/job-statistics-utils";

function job(workflow_id: number, statistic: string): JobStatisticsSummaryItem {
  return {
    workflow_id,
    workflow_name: `wf${workflow_id}`,
    workflow_visibility: "public",
    statistic,
    latest_run_id: 1,
    latest_run_created_at: "2026-12-21T00:00:00Z",
    success_count: 1,
    failed_count: 0,
    total_count: 1,
  };
}

const JOBS = [job(1, ""), job(2, "Backup"), job(2, "CheckMK")];

describe("selection key", () => {
  it("round-trips, including an empty and a piped statistic name", () => {
    for (const statistic of ["", "Backup", "a|b"]) {
      const selection = { workflowId: 2, statistic };
      expect(parseSelectionKey(selectionKey(selection))).toEqual(selection);
    }
    expect(parseSelectionKey("nope")).toBeNull();
  });
});

describe("selectionLabel", () => {
  it("adds the statistic only when it has a name", () => {
    expect(selectionLabel(JOBS[0])).toBe("wf1");
    expect(selectionLabel(JOBS[2])).toBe("wf2 - CheckMK");
  });
});

describe("resolveSelection", () => {
  it("returns the saved pair", () => {
    expect(resolveSelection(JOBS, { workflowId: 2, statistic: "CheckMK" })).toEqual({
      workflowId: 2,
      statistic: "CheckMK",
    });
  });
  it("takes the first statistic of the workflow for a card saved without one", () => {
    expect(resolveSelection(JOBS, { workflowId: 2 })).toEqual({
      workflowId: 2,
      statistic: "Backup",
    });
  });
  it("falls back to the first pair when the saved workflow has no data", () => {
    expect(resolveSelection(JOBS, { workflowId: 9, statistic: "x" })?.workflowId).toBe(1);
    expect(resolveSelection(JOBS, undefined)?.workflowId).toBe(1);
  });
  it("is null without any data", () => {
    expect(resolveSelection([], undefined)).toBeNull();
  });
});

describe("isListed", () => {
  it("is false for a pair that dropped out of the list", () => {
    expect(isListed(JOBS, { workflowId: 2, statistic: "Backup" })).toBe(true);
    expect(isListed(JOBS, { workflowId: 2, statistic: "Gone" })).toBe(false);
  });
});
