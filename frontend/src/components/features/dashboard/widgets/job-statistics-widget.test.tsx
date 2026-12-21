import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { JobStatisticsWidget } from "@/components/features/dashboard/widgets/job-statistics-widget";

const pieQuery = vi.fn();

function job(statistic: string) {
  return {
    workflow_id: 2,
    workflow_name: "Nightly",
    workflow_visibility: "public",
    statistic,
    latest_run_id: 5,
    latest_run_created_at: "2026-12-21T00:00:00Z",
    success_count: 1,
    failed_count: 0,
    total_count: 1,
  };
}

vi.mock("@/hooks/queries/use-job-statistics-jobs-query", () => ({
  useJobStatisticsJobsQuery: () => ({
    data: { jobs: [job("Backup"), job("CheckMK")] },
    isLoading: false,
    error: null,
  }),
}));
vi.mock("@/hooks/queries/use-job-statistics-pie-query", () => ({
  useJobStatisticsPieQuery: (workflowId: number | null, statistic: string) =>
    pieQuery(workflowId, statistic),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("JobStatisticsWidget", () => {
  it("reads the statistic saved in the card settings", () => {
    pieQuery.mockReturnValue({ data: undefined, isLoading: true, error: null });
    render(<JobStatisticsWidget settings={{ workflowId: 2, statistic: "CheckMK" }} />);
    expect(pieQuery).toHaveBeenLastCalledWith(2, "CheckMK");
  });

  it("shows the first statistic of the workflow for a card saved without one", () => {
    pieQuery.mockReturnValue({ data: undefined, isLoading: true, error: null });
    render(<JobStatisticsWidget settings={{ workflowId: 2 }} />);
    expect(pieQuery).toHaveBeenLastCalledWith(2, "Backup");
  });
});
