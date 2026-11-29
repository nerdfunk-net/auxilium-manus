import type { NodeProps } from "@xyflow/react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { NoteCanvasNode } from "../../types/workflow-canvas";
import { NoteNode } from "./note-node";

vi.mock("@xyflow/react", () => ({
  NodeResizer: ({ isVisible }: { isVisible: boolean }) =>
    isVisible ? <div data-testid="resizer" /> : null,
  Handle: () => <div data-testid="handle" />,
}));

afterEach(cleanup);

function renderNote(
  pluginConfig: Record<string, unknown> | undefined,
  selected = false,
) {
  const props = {
    id: "n1",
    data: { kind: "note", title: "Add Note", description: "", pluginConfig },
    selected,
  } as unknown as NodeProps<NoteCanvasNode>;
  return render(<NoteNode {...props} />);
}

describe("NoteNode", () => {
  it("renders Markdown formatting", () => {
    const { container } = renderNote({
      text: "# Title\n**bold** and *italic* and ~~gone~~\n- item",
    });
    expect(
      screen.getByRole("heading", { level: 1, name: "Title" }),
    ).toBeTruthy();
    expect(container.querySelector("strong")?.textContent).toBe("bold");
    expect(container.querySelector("em")?.textContent).toBe("italic");
    expect(container.querySelector("del")?.textContent).toBe("gone");
    expect(screen.getByRole("listitem").textContent).toBe("item");
  });

  it("keeps a single newline as a line break", () => {
    const { container } = renderNote({ text: "line one\nline two" });
    expect(container.querySelector("br")).not.toBeNull();
  });

  it("does not render raw HTML or images", () => {
    const { container } = renderNote({
      text: "<script>alert(1)</script><b>raw</b>\n\n![x](https://evil.example/p.png)",
    });
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
  });

  it("opens links in a new tab without a referrer", () => {
    renderNote({ text: "[docs](https://example.com)" });
    const link = screen.getByRole("link", { name: "docs" });
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toContain("noreferrer");
  });

  it("applies font size, font family, text and paper color", () => {
    const { container } = renderNote({
      text: "hi",
      font_size: 22,
      font_family: "mono",
      color: "#ff0000",
      background_color: "#00ff00",
    });
    const markdown = screen
      .getByText("hi")
      .closest("div[style]") as HTMLElement;
    expect(markdown.style.fontSize).toBe("22px");
    expect(markdown.style.fontFamily).toContain("monospace");
    expect(markdown.style.color).toBe("rgb(255, 0, 0)");
    expect((container.firstChild as HTMLElement).style.backgroundColor).toBe(
      "rgb(0, 255, 0)",
    );
  });

  it("falls back to the defaults without a config and has no handles", () => {
    renderNote(undefined);
    expect(
      screen.getByRole("heading", { level: 2, name: "Note" }),
    ).toBeTruthy();
    expect(screen.queryByTestId("handle")).toBeNull();
  });

  it("clamps a saved oversized font and ignores an inherited font key", () => {
    renderNote({ text: "big", font_size: 1e7, font_family: "constructor" });
    const markdown = screen.getByText("big").closest("div[style]") as HTMLElement;
    expect(markdown.style.fontSize).toBe("48px");
    expect(markdown.style.fontFamily).toContain("sans-serif");
  });

  it("keeps links out of node dragging", () => {
    renderNote({ text: "[docs](https://example.com)" });
    expect(screen.getByRole("link", { name: "docs" }).className).toContain("nodrag");
  });

  it("shows a hint for an empty note", () => {
    renderNote({ text: "   " });
    expect(screen.getByText("Empty note")).toBeTruthy();
  });

  it("shows the resizer and scrolls with the wheel only while selected", () => {
    renderNote({ text: "hi" }, false);
    expect(screen.queryByTestId("resizer")).toBeNull();
    expect(screen.getByTestId("note-node-body").className).not.toContain(
      "nowheel",
    );
    cleanup();
    renderNote({ text: "hi" }, true);
    expect(screen.getByTestId("resizer")).toBeTruthy();
    expect(screen.getByTestId("note-node-body").className).toContain("nowheel");
  });
});
