import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LinkedReportsField } from "./linked-reports-field";

const state = vi.hoisted(() => ({ permissions: [] as string[] }));

vi.mock("@/lib/auth-store", () => ({
  useAuthStore: (select: (s: unknown) => unknown) =>
    select({ user: { permissions: state.permissions, roles: [] } }),
}));
vi.mock("@/hooks/queries/use-report-definitions-query", () => ({
  useReportDefinitionsQuery: () => ({
    data: [
      { id: 1, name: "Other", datasets: ["x"] },
      { id: 2, name: "Inventory", datasets: ["inventory"] },
    ],
    isLoading: false,
    isError: false,
  }),
}));

describe("LinkedReportsField", () => {
  beforeEach(() => {
    state.permissions = ["reports:read"];
  });

  it("lists reports of this dataset first and adds a link", () => {
    const onChange = vi.fn();
    render(<LinkedReportsField dataset="inventory" value={[]} onChange={onChange} />);
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes[0].closest("label")?.textContent).toContain("Inventory");
    fireEvent.click(boxes[0]);
    expect(onChange).toHaveBeenCalledWith([{ report_id: 2, report_name: "Inventory" }]);
  });

  it("marks a deleted report and lets the user remove it", () => {
    const onChange = vi.fn();
    render(
      <LinkedReportsField
        dataset=""
        value={[{ report_id: 9, report_name: "Gone" }]}
        onChange={onChange}
      />,
    );
    expect(screen.getByText("no longer exists")).toBeTruthy();
    fireEvent.click(screen.getAllByRole("checkbox")[0]);
    expect(onChange).toHaveBeenCalledWith([]);
  });

  it("is read-only without reports:read", () => {
    state.permissions = [];
    render(
      <LinkedReportsField
        dataset=""
        value={[{ report_id: 9, report_name: "Kept" }]}
        onChange={vi.fn()}
      />,
    );
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getByText(/Linked: Kept/)).toBeTruthy();
  });
});
