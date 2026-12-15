import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { GitRepositoryRecord } from "@/hooks/queries/use-git-repositories-query";

import { GitFilesToolbar } from "./git-files-toolbar";

const repositories = [{ id: 1, name: "configs" } as GitRepositoryRecord];

function renderToolbar(selectedCount: number, onSync: (() => void) | null = null) {
  const onCompare = vi.fn();
  const onSearch = vi.fn();
  const onCaseSensitiveChange = vi.fn();
  const onAdvancedSearch = vi.fn();
  render(
    <GitFilesToolbar
      repositories={repositories}
      repoId={1}
      onRepoChange={vi.fn()}
      pattern=""
      onSearch={onSearch}
      caseSensitive={false}
      onCaseSensitiveChange={onCaseSensitiveChange}
      onAdvancedSearch={onAdvancedSearch}
      selectedCount={selectedCount}
      onCompare={onCompare}
      onSync={onSync}
      syncing={false}
    />,
  );
  return { onCompare, onSearch, onCaseSensitiveChange, onAdvancedSearch };
}

describe("GitFilesToolbar", () => {
  it("opens the advanced search from the button beside Match case", () => {
    const { onAdvancedSearch } = renderToolbar(0);
    fireEvent.click(screen.getByText("Advanced Search"));
    expect(onAdvancedSearch).toHaveBeenCalled();
  });

  it("offers Compare Selected only with exactly two selected files", () => {
    const { onCompare } = renderToolbar(2);
    fireEvent.click(screen.getByText("Compare Selected"));
    expect(onCompare).toHaveBeenCalled();
  });

  it("hints at a second file when one is selected, nothing for zero", () => {
    renderToolbar(1);
    expect(screen.queryByText("Compare Selected")).toBeNull();
    expect(screen.getByText(/Select one more file/)).toBeTruthy();
  });

  it("submits the glob trimmed", () => {
    const { onSearch } = renderToolbar(0);
    fireEvent.change(screen.getByLabelText("Search files by glob"), {
      target: { value: "  **/*.cfg " },
    });
    fireEvent.click(screen.getByLabelText("Search"));
    expect(onSearch).toHaveBeenCalledWith("**/*.cfg");
  });

  it("reports the Match case option", () => {
    const { onCaseSensitiveChange } = renderToolbar(0);
    fireEvent.click(screen.getByLabelText("Match case"));
    expect(onCaseSensitiveChange).toHaveBeenCalledWith(true);
  });

  it("hides the sync button without permission", () => {
    renderToolbar(0, null);
    expect(screen.queryByLabelText("Sync repository")).toBeNull();
  });
});
