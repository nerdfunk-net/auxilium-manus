import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/hooks/queries/use-git-files-queries", () => ({
  useGitFileHistoryQuery: () => ({
    isLoading: false,
    error: null,
    data: {
      path: "a.cfg",
      truncated: false,
      commits: [
        { hash: "h2", short_hash: "h2short", message: "second", author: "x", date: "2026-01-02T00:00:00Z", type: "edit" },
        { hash: "h1", short_hash: "h1short", message: "first", author: "x", date: "2026-01-01T00:00:00Z", type: "new" },
      ],
    },
  }),
}));

import { FileHistoryDialog } from "./file-history-dialog";

function renderDialog(selection: { path: string; ref: string | null }[] = []) {
  const onToggle = vi.fn();
  render(
    <FileHistoryDialog
      repoId={1}
      path="a.cfg"
      selection={selection}
      canSelectMore={selection.length < 2}
      onToggle={onToggle}
      onView={vi.fn()}
      onDownload={vi.fn()}
      onCompare={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  return onToggle;
}

describe("FileHistoryDialog selection", () => {
  it("selects a version by its checkbox and by clicking the row", () => {
    const onToggle = renderDialog();
    fireEvent.click(screen.getByLabelText("Select h2short"));
    expect(onToggle).toHaveBeenLastCalledWith(expect.objectContaining({ path: "a.cfg", ref: "h2", shortRef: "h2short" }));
    fireEvent.click(screen.getByText("first"));
    expect(onToggle).toHaveBeenLastCalledWith(expect.objectContaining({ path: "a.cfg", ref: "h1", shortRef: "h1short" }));
    expect(onToggle).toHaveBeenCalledTimes(2);
  });

  it("offers Compare Selected with two versions selected", () => {
    renderDialog([
      { path: "a.cfg", ref: "h1" },
      { path: "a.cfg", ref: "h2" },
    ]);
    expect(screen.getByText("Compare Selected")).toBeTruthy();
  });
});
