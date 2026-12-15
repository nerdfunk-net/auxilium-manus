import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const calls: string[] = [];
const model = {
  original: { dispose: () => calls.push("dispose original") },
  modified: { dispose: () => calls.push("dispose modified") },
};
const editor = {
  getModel: () => model,
  setModel: (value: unknown) => calls.push(`setModel(${String(value)})`),
};

vi.mock("next/dynamic", async () => {
  const React = await import("react");
  return {
    default: () =>
      function FakeDiffEditor({ onMount }: { onMount: (e: typeof editor) => void }) {
        React.useEffect(() => onMount(editor), [onMount]);
        return null;
      },
  };
});

import { WorkflowGitDiffViewer } from "./workflow-git-diff-viewer";

describe("WorkflowGitDiffViewer", () => {
  it("detaches the models from the diff widget before disposing them on unmount", () => {
    calls.length = 0;
    const { unmount } = render(<WorkflowGitDiffViewer original="a" modified="b" />);
    expect(calls).toEqual([]);
    unmount();
    expect(calls).toEqual(["setModel(null)", "dispose original", "dispose modified"]);
  });
});
