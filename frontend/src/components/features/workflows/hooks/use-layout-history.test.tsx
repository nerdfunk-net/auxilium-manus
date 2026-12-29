import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import type { CanvasGroup, PersistedCanvasNode, WorkflowCanvasEdge } from "../types/workflow-canvas";
import { LAYOUT_HISTORY_LIMIT, useLayoutHistory } from "./use-layout-history";

const markDirty = vi.fn();

const initialNodes = [
  { id: "a", type: "workflowNode", position: { x: 0, y: 0 }, data: {} },
] as unknown as PersistedCanvasNode[];

function setup() {
  return renderHook(() => {
    const [allNodes, setAllNodes] = useState(initialNodes);
    const [allEdges, setAllEdges] = useState<WorkflowCanvasEdge[]>([]);
    const [groups, setGroups] = useState<CanvasGroup[]>([]);
    const history = useLayoutHistory({
      allNodes,
      allEdges,
      groups,
      setAllNodes,
      setAllEdges,
      setGroups,
      markDirty,
    });
    return { allNodes, setAllNodes, history };
  });
}

type Hook = ReturnType<typeof setup>["result"];

function move(result: Hook, x: number) {
  act(() => result.current.history.record(["a"]));
  act(() =>
    result.current.setAllNodes((nodes) => nodes.map((n) => ({ ...n, position: { x, y: 0 } }))),
  );
}

const x = (result: Hook) => result.current.allNodes[0]?.position.x;

describe("useLayoutHistory", () => {
  it("undoes and redoes moves", () => {
    const { result } = setup();
    move(result, 10);
    move(result, 20);

    act(() => result.current.history.undo());
    expect(x(result)).toBe(10);
    act(() => result.current.history.undo());
    expect(x(result)).toBe(0);
    expect(result.current.history.canUndo).toBe(false);
    act(() => result.current.history.redo());
    expect(x(result)).toBe(10);
    expect(markDirty).toHaveBeenCalled();
  });

  it("drops the redo entries on a new move", () => {
    const { result } = setup();
    move(result, 10);
    act(() => result.current.history.undo());
    move(result, 30);
    expect(result.current.history.canRedo).toBe(false);
  });

  it("skips entries that would change nothing", () => {
    const { result } = setup();
    move(result, 10);
    act(() => result.current.history.record(["a"]));

    act(() => result.current.history.undo());
    expect(x(result)).toBe(0);
  });

  it("keeps a bounded number of entries", () => {
    const { result } = setup();
    for (let i = 1; i <= LAYOUT_HISTORY_LIMIT + 5; i += 1) move(result, i);
    for (let i = 0; i < LAYOUT_HISTORY_LIMIT + 5; i += 1) {
      act(() => result.current.history.undo());
    }
    expect(x(result)).toBe(5);
  });

  it("keeps redo when a recorded action moves nothing", () => {
    const { result } = setup();
    move(result, 10);
    act(() => result.current.history.undo());
    act(() => result.current.history.record(["a"]));
    expect(result.current.history.canRedo).toBe(true);
  });

  it("merges quick records with one key, but not across an undo", () => {
    const { result } = setup();
    const keyMove = (to: number) => {
      act(() => result.current.history.record(["a"], "keys:a"));
      act(() =>
        result.current.setAllNodes((ns) => ns.map((n) => ({ ...n, position: { x: to, y: 0 } }))),
      );
    };
    keyMove(1);
    keyMove(2);
    act(() => result.current.history.undo());
    expect(x(result)).toBe(0);
    keyMove(3);
    expect(result.current.history.canRedo).toBe(false);
    act(() => result.current.history.undo());
    expect(x(result)).toBe(0);
  });

  it("counts every change in its revision", () => {
    const { result } = setup();
    const start = result.current.history.getRevision();
    move(result, 10);
    const moved = result.current.history.getRevision();
    act(() => result.current.history.undo());
    expect(moved).toBeGreaterThan(start);
    expect(result.current.history.getRevision()).toBeGreaterThan(moved);
  });

  it("does not commit a no-op record against the canvas an undo left", () => {
    const { result } = setup();
    move(result, 10);
    act(() => result.current.history.record(["a"]));
    act(() => result.current.history.undo());
    expect(result.current.history.canUndo).toBe(false);
    expect(result.current.history.canRedo).toBe(true);
  });

  it("ignores undo while a mouse button is down", () => {
    const { result } = setup();
    move(result, 10);
    act(() => {
      window.dispatchEvent(new Event("pointerdown"));
      result.current.history.undo();
    });
    expect(x(result)).toBe(10);
    act(() => {
      window.dispatchEvent(new Event("pointerup"));
      result.current.history.undo();
    });
    expect(x(result)).toBe(0);
  });

  it("forgets on clear and on forget", () => {
    const { result } = setup();
    move(result, 10);
    act(() => result.current.history.forget(["a"]));
    expect(result.current.history.canUndo).toBe(false);
    move(result, 20);
    act(() => result.current.history.clear());
    expect(result.current.history.canUndo).toBe(false);
  });
});
