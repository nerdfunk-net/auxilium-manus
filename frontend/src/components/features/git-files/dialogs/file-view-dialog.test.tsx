import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { FileViewDialog } from "./file-view-dialog";

const content = { path: "a.cfg", ref: null, content: "one", size: 3, last_commit: { hash: "h1" } };

vi.mock("@/hooks/queries/use-git-files-queries", () => ({
  useGitFileContentQuery: () => ({ data: content, isLoading: false, error: null }),
  useGitFileSaveMutation: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-toast", () => ({ useToast: () => ({ toast: vi.fn() }) }));
vi.mock("../components/git-code-editor", () => ({
  GitCodeEditor: ({
    value,
    readOnly,
    onChange,
  }: {
    value: string;
    readOnly: boolean;
    onChange: (v: string) => void;
  }) => (
    <button data-testid="editor" data-readonly={readOnly} onClick={() => onChange("emitted")}>
      {value}
    </button>
  ),
}));

function open(canEdit: boolean) {
  render(
    <FileViewDialog repoId={1} target={{ path: "a.cfg", ref: null }} canEdit={canEdit} onClose={vi.fn()} />,
  );
}

describe("FileViewDialog edit mode", () => {
  it("stays read-only when the editor emits a change without Edit being pressed", () => {
    open(true);
    fireEvent.click(screen.getByTestId("editor"));
    expect(screen.queryByLabelText("Commit message")).toBeNull();
    expect(screen.getByTestId("editor").textContent).toBe("one");
  });

  it("offers no Edit button without git.files:write", () => {
    open(false);
    expect(screen.queryByRole("button", { name: /edit/i })).toBeNull();
  });

  it("enters edit mode only through the Edit button", () => {
    open(true);
    fireEvent.click(screen.getByRole("button", { name: /edit/i }));
    expect(screen.getByLabelText("Commit message")).toBeTruthy();
    expect(screen.getByTestId("editor").dataset.readonly).toBe("false");
  });
});
