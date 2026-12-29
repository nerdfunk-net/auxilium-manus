import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PersistedCanvasNode } from "../types/workflow-canvas";
import { useWorkflowCanvas } from "./use-workflow-canvas";

const runAutoLayout = vi.fn();
vi.mock("../utils/auto-layout", () => ({
  runAutoLayout: (...args: unknown[]) => runAutoLayout(...args),
}));

const step = {
  id: "a",
  type: "workflowNode",
  position: { x: 0, y: 0 },
  data: { kind: "get-config", title: "a" },
} as unknown as PersistedCanvasNode;

describe("undo while auto layout runs", () => {
  it("is blocked until the pass has finished", async () => {
    let finish: (value: unknown) => void = () => undefined;
    runAutoLayout.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const { result } = renderHook(() => useWorkflowCanvas());
    act(() =>
      result.current.applyLoadedCanvas({
        nodes: [step],
        edges: [],
        groups: [],
        staticAttributes: [],
      }),
    );
    act(() => result.current.handleIncomeHandleSideChange("a", "top"));
    expect(result.current.layoutHistory.canUndo).toBe(true);

    let pending: Promise<void> | undefined;
    act(() => {
      pending = result.current.handleAutoLayout(null, "snake");
    });
    expect(result.current.layoutHistory.canUndo).toBe(false);
    act(() => result.current.layoutHistory.undo());
    expect(result.current.allNodes[0].data.incomeHandleSide).toBe("top");

    await act(async () => {
      finish({ nodes: [], movedNodeIds: [], sidesById: new Map() });
      await pending;
    });
    expect(result.current.layoutHistory.canUndo).toBe(true);
  });
});
