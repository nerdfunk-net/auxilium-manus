import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { FileTable } from "./file-table";

const file = {
  name: "r1.cfg",
  path: "config/r1.cfg",
  size: 2048,
  last_commit: {
    hash: "abcdef1234567890",
    short_hash: "abcdef12",
    message: "edit r1",
    author: "a",
    date: "2026-01-02T03:04:05+00:00",
  },
};

function renderTable(overrides: Partial<React.ComponentProps<typeof FileTable>> = {}) {
  const handlers = {
    onToggle: vi.fn(),
    onView: vi.fn(),
    onHistory: vi.fn(),
    onDownload: vi.fn(),
  };
  render(
    <FileTable
      files={[file]}
      isSelected={() => false}
      canSelectMore
      {...handlers}
      {...overrides}
    />,
  );
  return handlers;
}

describe("FileTable", () => {
  it("shows size, last commit and fires the three actions", () => {
    const handlers = renderTable();
    expect(screen.getByText("2.0 KB")).toBeTruthy();
    expect(screen.getByText("abcdef12")).toBeTruthy();
    expect(screen.getByText("edit r1")).toBeTruthy();

    fireEvent.click(screen.getByLabelText("View config/r1.cfg"));
    fireEvent.click(screen.getByLabelText("History of config/r1.cfg"));
    fireEvent.click(screen.getByLabelText("Download config/r1.cfg"));
    fireEvent.click(screen.getByLabelText("Select config/r1.cfg"));
    expect(handlers.onView).toHaveBeenCalledWith(file);
    expect(handlers.onHistory).toHaveBeenCalledWith(file);
    expect(handlers.onDownload).toHaveBeenCalledWith(file);
    expect(handlers.onToggle).toHaveBeenCalledWith(file);
  });

  it("disables an unselected checkbox once two files are selected", () => {
    renderTable({ canSelectMore: false });
    expect(screen.getByLabelText("Select config/r1.cfg").hasAttribute("disabled")).toBe(true);
  });

  it("shows the full path for search results", () => {
    renderTable({ showPath: true });
    expect(screen.getByText("config/r1.cfg")).toBeTruthy();
  });
});

describe("FileTable column resizing", () => {
  it("offers a resize handle per resizable column and widens one by keyboard", () => {
    renderTable();
    const handle = screen.getByLabelText("Resize Filename column");
    expect(handle.getAttribute("aria-valuenow")).toBe("240");
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(handle.getAttribute("aria-valuenow")).toBe("256");
    expect(screen.getAllByRole("separator")).toHaveLength(4);
  });
});

describe("FileTable row click", () => {
  it("toggles the selection when the row is clicked, but not when an action is", () => {
    const handlers = renderTable();
    fireEvent.click(screen.getByText("edit r1"));
    expect(handlers.onToggle).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByLabelText("View config/r1.cfg"));
    expect(handlers.onToggle).toHaveBeenCalledTimes(1);
  });

  it("ignores a row click once two other files are selected", () => {
    const handlers = renderTable({ canSelectMore: false });
    fireEvent.click(screen.getByText("edit r1"));
    expect(handlers.onToggle).not.toHaveBeenCalled();
  });
});
