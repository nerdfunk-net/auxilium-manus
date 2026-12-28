import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useWorkflowBuilderStore } from "@/components/features/workflows/hooks/use-workflow-builder-store";

import { RecentRunsWidget } from "./recent-runs-widget";

const push = vi.fn();
const requestWorkflowLoad = vi.fn();
const useRecentRuns = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/hooks/queries/use-dashboard-recent-runs-query", () => ({
  useDashboardRecentRunsQuery: (limit: number) => useRecentRuns(limit),
}));

const RUN = {
  run_id: 1,
  workflow_id: 7,
  workflow_name: "Backup",
  status: "success",
  trigger_type: "manual",
  triggered_by_username: "admin",
  started_at: null,
  finished_at: null,
  created_at: "2026-12-28T10:00:00Z",
};

function openRuns() {
  fireEvent.click(screen.getByRole("button", { name: "Open runs of Backup" }));
}

describe("RecentRunsWidget", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useRecentRuns.mockReturnValue({ data: { runs: [RUN] }, isLoading: false, error: null });
    useWorkflowBuilderStore.setState({ workflowId: null, isDirty: false, requestWorkflowLoad });
  });

  it.each([
    [undefined, 10],
    [{ runCount: 50 }, 50],
    [{ runCount: 7 }, 10],
    [{ runCount: "25" }, 10],
  ])("asks for the saved run count (%o)", (settings, expected) => {
    render(<RecentRunsWidget settings={settings} />);
    expect(useRecentRuns).toHaveBeenLastCalledWith(expected);
  });

  it("scrolls the list and has no View all runs link", () => {
    render(<RecentRunsWidget />);
    expect([...screen.getByRole("list").classList]).toEqual(
      expect.arrayContaining(["min-h-0", "flex-1", "overflow-y-auto"]),
    );
    expect(screen.queryByText("View all runs")).toBeNull();
  });

  it("loads the row's workflow and hands off to its runs page", () => {
    render(<RecentRunsWidget />);
    openRuns();
    expect(requestWorkflowLoad).toHaveBeenCalledWith(7, true);
    expect(push).toHaveBeenCalledWith("/workflows");
  });

  it("goes straight to the runs page for the loaded workflow, even with unsaved edits", () => {
    useWorkflowBuilderStore.setState({ workflowId: 7, isDirty: true });
    render(<RecentRunsWidget />);
    openRuns();
    expect(push).toHaveBeenCalledWith("/workflows/runs");
    expect(requestWorkflowLoad).not.toHaveBeenCalled();
  });

  it("asks before discarding another workflow's unsaved edits", () => {
    useWorkflowBuilderStore.setState({ workflowId: 3, isDirty: true });
    render(<RecentRunsWidget />);
    openRuns();
    expect(requestWorkflowLoad).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Discard & load" }));
    expect(requestWorkflowLoad).toHaveBeenCalledWith(7, true);
  });
});
