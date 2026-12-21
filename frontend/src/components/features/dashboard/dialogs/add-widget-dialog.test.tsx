import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { WIDGET_CATEGORIES } from "@/components/features/dashboard/constants/widget-categories";
import { previewKindOf } from "@/components/features/dashboard/components/widget-preview";
import { AddWidgetDialog } from "@/components/features/dashboard/dialogs/add-widget-dialog";
import { WIDGET_REGISTRY } from "@/components/features/dashboard/registry/widget-registry";
import type { WidgetId } from "@/components/features/dashboard/types/dashboard";

afterEach(cleanup);

function renderDialog(active: WidgetId[] = [], onAdd = vi.fn(), onOpenChange = vi.fn()) {
  render(
    <AddWidgetDialog
      activeWidgetIds={new Set(active)}
      onAdd={onAdd}
      onOpenChange={onOpenChange}
      open
    />,
  );
  return { onAdd, onOpenChange };
}

describe("widget registry", () => {
  it("gives every card a known category and a preview illustration", () => {
    const known = new Set(WIDGET_CATEGORIES.map((c) => c.id));
    for (const widget of Object.values(WIDGET_REGISTRY)) {
      expect(known.has(widget.category), widget.id).toBe(true);
      expect(previewKindOf(widget.id), widget.id).toBeTruthy();
    }
  });
});

describe("AddWidgetDialog", () => {
  it("lists every category as a tree with its cards", () => {
    renderDialog();
    const tree = screen.getByRole("tree");
    for (const category of WIDGET_CATEGORIES) {
      expect(within(tree).getByRole("treeitem", { name: new RegExp(category.label) })).toBeTruthy();
    }
    expect(within(tree).getByRole("treeitem", { name: /Runs over Time/ })).toBeTruthy();
    expect(within(tree).getByRole("treeitem", { name: /Schedule Calendar/ })).toBeTruthy();
  });

  it("shows the preview and description of the selected card", () => {
    renderDialog();
    fireEvent.click(screen.getByRole("treeitem", { name: /Runs by Status/ }));
    expect(screen.getByRole("heading", { name: "Runs by Status" })).toBeTruthy();
    expect(screen.getByText(/Succeeded, failed, cancelled and running/)).toBeTruthy();
    expect(document.querySelector('[data-preview="area"]')).toBeTruthy();
  });

  it("adds the selected card and closes", () => {
    const { onAdd, onOpenChange } = renderDialog();
    fireEvent.click(screen.getByRole("treeitem", { name: /Failed Runs/ }));
    fireEvent.click(screen.getByRole("button", { name: "Add card" }));
    expect(onAdd).toHaveBeenCalledWith("kpi-failed");
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("marks a card that is already on the dashboard and does not add it twice", () => {
    const { onAdd } = renderDialog(["recent-runs"]);
    fireEvent.click(screen.getByRole("treeitem", { name: /Recent Runs/ }));
    const button = screen.getByRole("button", { name: "Already on your dashboard" });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(button);
    expect(onAdd).not.toHaveBeenCalled();
  });

  it("keeps a multi-instance card addable and says how many are on the dashboard", () => {
    const onAdd = vi.fn();
    render(
      <AddWidgetDialog
        activeWidgetIds={new Set<WidgetId>(["device-data"])}
        instanceCounts={new Map<WidgetId, number>([["device-data", 2]])}
        onAdd={onAdd}
        onOpenChange={vi.fn()}
        open
      />,
    );
    fireEvent.click(screen.getByRole("treeitem", { name: /Stored Data/ }));
    expect(screen.getByLabelText("2 on your dashboard")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Add another card" }));
    expect(onAdd).toHaveBeenCalledWith("device-data");
  });

  it("preselects an unused card before a multi-instance card that is already there", () => {
    renderDialog([
      "kpi-runs",
      "kpi-success-rate",
      "kpi-failed",
      "kpi-workflows",
      "kpi-schedules",
      "job-statistics",
    ]);
    expect(screen.getByRole("heading", { name: "Runs over Time" })).toBeTruthy();
  });

  it("preselects the first card that is not on the dashboard yet", () => {
    renderDialog(["kpi-runs"]);
    expect(screen.getByRole("heading", { name: "Success Rate" })).toBeTruthy();
  });

  it("folds a category away and back", () => {
    renderDialog();
    const category = screen.getByRole("treeitem", { name: /Charts/ });
    fireEvent.click(category);
    expect(screen.queryByRole("treeitem", { name: /Runs over Time/ })).toBeNull();
    fireEvent.click(category);
    expect(screen.getByRole("treeitem", { name: /Runs over Time/ })).toBeTruthy();
  });
});
