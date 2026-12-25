import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SchedulesPage } from "./schedules-page";

const h = vi.hoisted(() => ({
  runNow: { mutate: vi.fn(), isPending: false },
  reports: { data: [] as unknown[], isLoading: false, error: null },
  permissions: [] as string[],
  reportRun: vi.fn(),
  state: { data: undefined, isLoading: false, error: null } as {
    data: unknown[] | undefined;
    isLoading: boolean;
    error: Error | null;
  },
}));
vi.mock("./hooks/use-schedules-query", () => ({ useSchedulesQuery: () => h.state }));
vi.mock("./hooks/use-schedule-mutations", () => ({
  useScheduleMutations: () => ({
    deleteSchedule: { mutateAsync: vi.fn(), isPending: false },
    toggleSchedule: { mutateAsync: vi.fn(), isPending: false },
    runNow: h.runNow,
  }),
}));
vi.mock("./hooks/use-report-schedules-query", () => ({
  useReportSchedulesQuery: () => h.reports,
}));
vi.mock("./hooks/use-report-schedule-mutations", () => ({
  useReportScheduleMutations: () => ({
    updateSchedule: { mutate: vi.fn(), isPending: false },
    deleteSchedule: { mutate: vi.fn(), isPending: false },
    runNow: { mutate: h.reportRun, isPending: false },
  }),
}));
vi.mock("@/lib/auth-store", () => ({
  useAuthStore: (select: (state: unknown) => unknown) =>
    select({ user: { permissions: h.permissions, roles: [] } }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("./dialogs/schedule-editor-dialog", () => ({ ScheduleEditorDialog: () => null }));
vi.mock("./components/schedule-calendar", () => ({
  ScheduleCalendar: () => <div data-testid="schedule-calendar" />,
}));

const ALL = ["workflows:execute", "reports:read", "reports:write"];

beforeEach(() => {
  h.permissions = ALL;
  h.reports = { data: [], isLoading: false, error: null };
  h.reportRun.mockReset();
});

afterEach(() => {
  cleanup();
  h.state = { data: undefined, isLoading: false, error: null };
});

describe("SchedulesPage", () => {
  it("opens the calendar from the Calendar tab and returns to the list", async () => {
    h.state = { data: [], isLoading: false, error: null };
    render(<SchedulesPage />);
    expect(screen.queryByTestId("schedule-calendar")).toBeNull();

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Calendar" }));
    expect(await screen.findByTestId("schedule-calendar")).toBeTruthy();
    expect(screen.queryByText("No schedules yet.")).toBeNull();

    fireEvent.mouseDown(screen.getByRole("tab", { name: "List" }));
    expect(screen.getByText("No schedules yet.")).toBeTruthy();
    expect(screen.queryByTestId("schedule-calendar")).toBeNull();
  });

  it("shows the empty state when the list loaded and is empty", () => {
    h.state = { data: [], isLoading: false, error: null };
    render(<SchedulesPage />);
    expect(screen.getByText("No schedules yet.")).toBeTruthy();
  });

  it("shows the error, not the empty state, when the list could not be loaded", () => {
    h.state = { data: undefined, isLoading: false, error: new Error("Permission denied: schedules:read required") };
    render(<SchedulesPage />);
    expect(screen.getByText("Permission denied: schedules:read required")).toBeTruthy();
    expect(screen.queryByText("No schedules yet.")).toBeNull();
  });

  it("starts a run for the schedule only after the user confirms", () => {
    h.state = {
      data: [
        {
          id: 5,
          workflow_id: 9,
          workflow_name: "Backup",
          name: "Nightly",
          schedule_type: "cron",
          cron_expression: "0 2 * * *",
          run_at: null,
          enabled: true,
          run_inputs: {},
          concurrency_limit: 1,
          last_triggered_at: null,
        },
      ],
      isLoading: false,
      error: null,
    };
    render(<SchedulesPage />);
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(h.runNow.mutate).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Run now" }));
    expect(h.runNow.mutate).toHaveBeenCalledWith(
      { id: 5, workflowId: 9 },
      expect.objectContaining({ onSettled: expect.any(Function) }),
    );
  });
});

const REPORT_SCHEDULE = {
  id: 4,
  definition_id: 1,
  report_name: "Fleet",
  name: "Weekly fleet",
  schedule_type: "cron",
  cron_expression: "0 6 * * 1",
  run_at: null,
  enabled: true,
  email: { to: ["ops@example.org"] },
  mattermost: null,
  last_triggered_at: null,
  last_status: "failed",
  can_manage: true,
};

describe("SchedulesPage report schedules", () => {
  beforeEach(() => {
    h.state = { data: [], isLoading: false, error: null };
    h.reports = { data: [REPORT_SCHEDULE], isLoading: false, error: null };
  });

  it("lists a report schedule with its delivery and last failure", () => {
    render(<SchedulesPage />);
    const row = screen.getByRole("row", { name: /Weekly fleet/ });
    expect(within(row).getByText("Report")).toBeTruthy();
    expect(within(row).getByText("Email to ops@example.org")).toBeTruthy();
    expect(within(row).getByText("failed")).toBeTruthy();
  });

  it("runs a report only after confirmation", () => {
    render(<SchedulesPage />);
    fireEvent.click(screen.getByRole("button", { name: "Run report now" }));
    expect(h.reportRun).not.toHaveBeenCalled();

    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Run now" }));
    expect(h.reportRun).toHaveBeenCalledWith(4, expect.anything());
  });

  it("offers no changes on somebody else's schedule", () => {
    h.reports = {
      data: [{ ...REPORT_SCHEDULE, can_manage: false }],
      isLoading: false,
      error: null,
    };
    render(<SchedulesPage />);
    expect(screen.queryByRole("button", { name: "Run report now" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete report schedule" })).toBeNull();
    expect((screen.getByRole("switch") as HTMLButtonElement).disabled).toBe(true);
  });

  it("offers a reader the history but no changes", () => {
    h.permissions = ["reports:read"];
    render(<SchedulesPage />);
    expect(screen.getByRole("button", { name: "Show history" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Run report now" })).toBeNull();
    expect(screen.queryByRole("button", { name: /New/ })).toBeNull();
  });
});
