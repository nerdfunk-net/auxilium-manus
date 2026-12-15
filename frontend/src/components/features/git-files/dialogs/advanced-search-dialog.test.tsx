import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { GitRegexSearchResponse } from "../types/git-files";
import { AdvancedSearchDialog } from "./advanced-search-dialog";

const mutate = vi.fn();
let state: {
  data?: GitRegexSearchResponse;
  error?: Error;
  isPending: boolean;
} = {
  isPending: false,
};

vi.mock("@/hooks/queries/use-git-files-queries", () => ({
  useGitRegexSearchMutation: () => ({ ...state, mutate, reset: vi.fn() }),
}));

const current: GitRegexSearchResponse = {
  mode: "current",
  hits: [
    {
      path: "a/r1.cfg",
      line_number: 7,
      line: "ntp server 10.0.0.1",
      commit: null,
    },
  ],
  truncated: false,
  stopped_files: 0,
  files_scanned: 12,
  skipped_files: 30,
};

const history: GitRegexSearchResponse = {
  mode: "history",
  hits: [
    {
      path: "a/r1.cfg",
      line_number: null,
      line: null,
      commit: {
        hash: "h1",
        short_hash: "h1short",
        message: "drop ntp",
        date: "2026-11-01T10:00:00+00:00",
        view_ref: "parent1",
        change: "D",
      },
    },
  ],
  truncated: true,
  stopped_files: 2,
  files_scanned: null,
  skipped_files: null,
};

function open(onView = vi.fn()) {
  render(
    <AdvancedSearchDialog repoId={1} open defaultIgnoreCase onView={onView} onClose={vi.fn()} />,
  );
  return onView;
}

describe("AdvancedSearchDialog", () => {
  beforeEach(() => {
    mutate.mockReset();
    state = { isPending: false };
  });

  it("refuses an empty expression and sends nothing", async () => {
    open();
    fireEvent.click(screen.getByText("Search"));
    expect(await screen.findByText("Enter a regular expression")).toBeTruthy();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("submits the form values, ignore case coming from the toolbar", async () => {
    open();
    fireEvent.change(screen.getByLabelText("Regular expression"), {
      target: { value: " .*ntp.* " },
    });
    fireEvent.change(screen.getByLabelText("File name filter"), {
      target: { value: "*.cfg" },
    });
    fireEvent.click(screen.getByText("Search"));
    await waitFor(() => expect(mutate).toHaveBeenCalled());
    expect(mutate.mock.calls[0][0]).toEqual({
      pattern: ".*ntp.*",
      file_filter: "*.cfg",
      directory: "",
      ignore_case: true,
      include_history: false,
    });
  });

  it("opens a current hit in the working tree", () => {
    state = { data: current, isPending: false };
    const onView = open();
    expect(screen.getByText("ntp server 10.0.0.1")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("View a/r1.cfg"));
    expect(onView).toHaveBeenCalledWith({
      path: "a/r1.cfg",
      ref: null,
      focus: { line: 7 },
    });
  });

  it("opens a history hit at the revision the backend names, and shows the limits", () => {
    state = { data: history, isPending: false };
    const onView = open();
    expect(screen.getByText("Removed")).toBeTruthy();
    expect(screen.getByText(/cut short/)).toBeTruthy();
    expect(screen.getByText(/2 file\(s\) were not searched/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("View a/r1.cfg"));
    expect(onView).toHaveBeenCalledWith({
      path: "a/r1.cfg",
      ref: "parent1",
      shortRef: "h1short",
      date: "2026-11-01T10:00:00+00:00",
    });
    // git names the commit, not the line: nothing is marked.
    expect(onView.mock.calls[0][0].focus).toBeUndefined();
  });

  it("shows the server's error and the empty result", () => {
    state = {
      error: new Error("The regular expression is not valid"),
      isPending: false,
    };
    open();
    expect(screen.getByText("The regular expression is not valid")).toBeTruthy();
  });

  it("says when nothing matched", () => {
    state = { data: { ...current, hits: [] }, isPending: false };
    open();
    expect(screen.getByText("Nothing matched.")).toBeTruthy();
  });

  it("counts searched and skipped files apart", () => {
    state = { data: current, isPending: false };
    open();
    expect(screen.getByText(/1 hit in 12 files searched, 30 skipped/)).toBeTruthy();
  });

  it("does not claim 'Nothing matched' when the search was incomplete", () => {
    state = { data: { ...current, hits: [], stopped_files: 3 }, isPending: false };
    open();
    expect(screen.queryByText("Nothing matched.")).toBeNull();
    expect(screen.getByText(/the search is incomplete/)).toBeTruthy();
  });

  it("cannot open a hit that has no revision to show", () => {
    const orphan = {
      ...history,
      hits: [{ ...history.hits[0], commit: { ...history.hits[0].commit!, view_ref: null } }],
    };
    state = { data: orphan, isPending: false };
    open();
    expect((screen.getByLabelText("View a/r1.cfg") as HTMLButtonElement).disabled).toBe(true);
  });

  it("takes Ignore case from the toolbar's Match case as it is when the dialog opens", async () => {
    const view = render(
      <AdvancedSearchDialog
        repoId={1}
        open={false}
        defaultIgnoreCase
        onView={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    view.rerender(
      <AdvancedSearchDialog
        repoId={1}
        open
        defaultIgnoreCase={false}
        onView={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    fireEvent.change(screen.getByLabelText("Regular expression"), { target: { value: "x" } });
    fireEvent.click(screen.getByText("Search"));
    await waitFor(() => expect(mutate).toHaveBeenCalled());
    expect(mutate.mock.calls[0][0].ignore_case).toBe(false);
  });
});
