import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { DiffRow } from "../utils/line-diff";
import { LineDiffView } from "./line-diff-view";

afterEach(cleanup);

const ROWS: DiffRow[] = [
  { kind: "context", text: "same" },
  { kind: "removed", text: "old" },
  { kind: "added", text: "new" },
  { kind: "gap", text: "", hidden: 12 },
];

describe("LineDiffView", () => {
  it("is named by the label it is given", () => {
    render(<LineDiffView rows={ROWS} label="Proposed changes" />);
    expect(screen.getByLabelText("Proposed changes")).toBeTruthy();
  });

  it("marks each row and collapses a gap into a count", () => {
    const { container } = render(<LineDiffView rows={ROWS} label="x" />);
    const rows = [...container.querySelectorAll("pre > div")];
    expect(rows.map((row) => row.textContent)).toEqual([
      " same",
      "-old",
      "+new",
      " … 12 unchanged lines …",
    ]);
  });

  it("tints added and removed rows and mutes a gap", () => {
    const { container } = render(<LineDiffView rows={ROWS} label="x" />);
    const [context, removed, added, gap] = [
      ...container.querySelectorAll("pre > div"),
    ];
    expect(context.className).not.toMatch(/bg-|italic/);
    expect(removed.className).toContain("bg-destructive/10");
    expect(added.className).toContain("bg-primary/10");
    expect(gap.className).toContain("italic");
  });

  it("shows line text as text, never as markup", () => {
    const { container } = render(
      <LineDiffView
        rows={[{ kind: "added", text: "<b>bold</b>" }]}
        label="x"
      />,
    );
    expect(container.querySelector("b")).toBeNull();
    expect(screen.getByText("<b>bold</b>")).toBeTruthy();
  });
});
