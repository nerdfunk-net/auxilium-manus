import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ProjectedCanvasNode } from "../types/workflow-canvas";
import { useWorkflowBuilderStore } from "../hooks/use-workflow-builder-store";
import { NodeConfigModal } from "./node-config-modal";

const NODE = {
  id: "n1",
  type: "workflow",
  position: { x: 0, y: 0 },
  data: { kind: "unknown-kind", title: "My step", pluginConfig: {} },
} as unknown as ProjectedCanvasNode;

function open(onCancel = vi.fn()) {
  useWorkflowBuilderStore.setState({ configModalNodeId: "n1" });
  render(<NodeConfigModal nodes={[NODE]} onCancel={onCancel} />);
  return onCancel;
}

const isOpen = () => useWorkflowBuilderStore.getState().configModalNodeId !== null;

describe("NodeConfigModal cancel wiring", () => {
  beforeEach(() => useWorkflowBuilderStore.setState({ configModalNodeId: null }));

  it("footer Close keeps the edits", () => {
    const onCancel = open();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onCancel).not.toHaveBeenCalled();
    expect(isOpen()).toBe(false);
  });

  it("footer Cancel restores and closes", () => {
    const onCancel = open();
    fireEvent.click(screen.getAllByRole("button", { name: "Cancel" })[1]);
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(isOpen()).toBe(false);
  });

  it("the X is named Cancel and restores", () => {
    const onCancel = open();
    // Footer Close is the only control named Close; the X carries the Cancel name.
    expect(screen.getAllByRole("button", { name: "Close" })).toHaveLength(1);
    fireEvent.click(screen.getAllByRole("button", { name: "Cancel" })[0]);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("Escape restores", () => {
    const onCancel = open();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(isOpen()).toBe(false);
  });

  it("a click outside keeps the edits", async () => {
    const onCancel = open();
    // Radix arms its outside-click listener one tick after mount.
    await new Promise((resolve) => setTimeout(resolve, 10));
    const overlay = document.querySelector('[data-slot="dialog-overlay"]') as Element;
    fireEvent.pointerDown(overlay);
    fireEvent.click(overlay);
    expect(onCancel).not.toHaveBeenCalled();
    expect(isOpen()).toBe(false);
  });
});
