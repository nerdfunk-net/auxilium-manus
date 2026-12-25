import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ReportScheduleEditorDialog } from "./report-schedule-editor-dialog";

const h = vi.hoisted(() => ({
  update: vi.fn(),
  create: vi.fn(),
  toast: vi.fn(),
  permissions: [] as string[],
}));
vi.mock("../hooks/use-report-schedule-mutations", () => ({
  useReportScheduleMutations: () => ({
    createSchedule: { mutate: h.create, isPending: false },
    updateSchedule: { mutate: h.update, isPending: false },
  }),
}));
vi.mock("@/hooks/queries/use-report-definitions-query", () => ({
  useReportDefinitionsQuery: () => ({ data: [{ id: 1, name: "Fleet" }] }),
  useReportDefinitionQuery: () => ({ data: { default_recipients: ["team@example.org"] } }),
}));
vi.mock("@/hooks/queries/use-mattermost-sources-query", () => ({
  useMattermostSourcesQuery: () => ({ data: { sources: [] } }),
}));
vi.mock("@/hooks/use-toast", () => ({ useToast: () => ({ toast: h.toast }) }));
vi.mock("@/lib/auth-store", () => ({
  useAuthStore: (select: (state: unknown) => unknown) =>
    select({ user: { permissions: h.permissions, roles: [] } }),
}));

const SCHEDULE = {
  id: 4,
  definition_id: 1,
  report_name: "Fleet",
  name: "Weekly",
  schedule_type: "cron" as const,
  cron_expression: "0 6 * * 1",
  run_at: null,
  enabled: true,
  email: null,
  mattermost: null,
  last_triggered_at: null,
  last_status: null,
  can_manage: true,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

beforeEach(() => {
  h.permissions = ["mail:send", "reports:send", "sources.mattermost:read"];
  h.update.mockReset();
});
afterEach(cleanup);

function save() {
  fireEvent.click(screen.getByRole("button", { name: "Save schedule" }));
}

describe("ReportScheduleEditorDialog", () => {
  it("proposes the report's recipients when email is switched on", () => {
    render(<ReportScheduleEditorDialog onOpenChange={vi.fn()} schedule={SCHEDULE} />);
    fireEvent.click(screen.getByRole("switch", { name: "Send by email" }));
    save();

    expect(h.update.mock.calls[0]?.[0].data.email.to).toEqual(["team@example.org"]);
  });

  it("does not send a delivery the user may not set up, so it is kept", () => {
    h.permissions = [];
    render(<ReportScheduleEditorDialog onOpenChange={vi.fn()} schedule={SCHEDULE} />);
    expect(screen.queryByRole("switch", { name: "Send by email" })).toBeNull();
    save();

    const data = h.update.mock.calls[0]?.[0].data;
    expect(data).not.toHaveProperty("email");
    expect(data).not.toHaveProperty("mattermost");
  });

  it("offers email only with both mail permissions", () => {
    h.permissions = ["mail:send"];
    render(<ReportScheduleEditorDialog onOpenChange={vi.fn()} schedule={SCHEDULE} />);
    expect(screen.queryByRole("switch", { name: "Send by email" })).toBeNull();
  });

  it("does not save an incomplete Mattermost target", () => {
    render(<ReportScheduleEditorDialog onOpenChange={vi.fn()} schedule={SCHEDULE} />);
    fireEvent.click(screen.getByRole("switch", { name: "Announce in Mattermost" }));
    save();

    expect(h.update).not.toHaveBeenCalled();
    expect(h.toast).toHaveBeenCalled();
  });
});
