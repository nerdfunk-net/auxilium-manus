import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { WorkflowCanvasEdge } from "../types/workflow-canvas";
import { SelectedEdgePanel } from "./selected-edge-panel";

afterEach(cleanup);

const EDGE = {
  id: "e1",
  source: "a",
  target: "b",
  data: { edgeStyle: "bezier" },
} as WorkflowCanvasEdge;

describe("SelectedEdgePanel edge style", () => {
  it("offers the Smart style and reports the choice", () => {
    const onEdgeStyleChange = vi.fn();
    render(
      <SelectedEdgePanel edge={EDGE} onEdgeStyleChange={onEdgeStyleChange} />,
    );

    fireEvent.click(screen.getByRole("button", { name: /smart/i }));

    expect(onEdgeStyleChange).toHaveBeenCalledWith("e1", "smart");
  });

  it("describes the Smart style when it is selected", () => {
    const edge = {
      ...EDGE,
      data: { edgeStyle: "smart" },
    } as WorkflowCanvasEdge;
    render(<SelectedEdgePanel edge={edge} />);

    expect(screen.getByText(/routes around the other steps/i)).toBeTruthy();
  });
});
