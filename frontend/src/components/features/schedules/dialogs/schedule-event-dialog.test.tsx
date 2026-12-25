import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ScheduleEventDialog } from "@/components/features/schedules/dialogs/schedule-event-dialog";
import type { ScheduleCalendarEvent } from "@/components/features/schedules/types/schedule-calendar";

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

afterEach(cleanup);

const RUN: ScheduleCalendarEvent = {
  id: "run-4",
  kind: "run",
  target: "workflow",
  workflow_id: 3,
  workflow_name: "backup",
  schedule_id: 7,
  schedule_name: "nightly",
  start: "2030-03-14T02:00:00Z",
  end: "2030-03-14T02:12:00Z",
  status: "success",
  run_id: 4,
};

describe("ScheduleEventDialog", () => {
  it("renders nothing while no event is selected", () => {
    render(<ScheduleEventDialog event={null} onOpenChange={vi.fn()} />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows start and stop of a past run and links to the runs page", () => {
    render(<ScheduleEventDialog event={RUN} onOpenChange={vi.fn()} />);
    expect(screen.getByText("backup")).toBeTruthy();
    expect(screen.getByText(/–/)).toBeTruthy(); // "<start> – <stop>"
    expect(screen.getByText("#4")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open runs" }).getAttribute("href")).toBe(
      "/workflows/runs",
    );
  });

  it("says still running when a run has no stop yet", () => {
    render(<ScheduleEventDialog event={{ ...RUN, end: null, status: "running" }} onOpenChange={vi.fn()} />);
    expect(screen.getByText(/still running/)).toBeTruthy();
  });

  it("shows only the scheduled start of a planned fire", () => {
    render(
      <ScheduleEventDialog
        event={{ ...RUN, id: "planned-7-x", kind: "planned", end: null, status: null, run_id: null }}
        onOpenChange={vi.fn()}
      />,
    );
    expect(screen.getByText(/^Scheduled start /)).toBeTruthy();
    expect(screen.queryByText("Run")).toBeNull();
    expect(screen.getByRole("link", { name: "Open schedules" }).getAttribute("href")).toBe(
      "/schedules",
    );
  });
});
