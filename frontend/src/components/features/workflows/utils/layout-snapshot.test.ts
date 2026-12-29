import { describe, expect, it } from "vitest";

import { FOREGROUND_Z_INDEX } from "../types/workflow-canvas";
import type { CanvasGroup, PersistedCanvasNode, WorkflowCanvasEdge } from "../types/workflow-canvas";
import { applyLayout, captureLayout, type LayoutArrays } from "./layout-snapshot";

function node(id: string, x: number, extra: Record<string, unknown> = {}) {
  return {
    id,
    type: "workflowNode",
    position: { x, y: 0 },
    data: { kind: "get-config", title: id, pluginConfig: {} },
    ...extra,
  } as unknown as PersistedCanvasNode;
}

const group: CanvasGroup = {
  id: "g1",
  title: "g1",
  nodeIds: [],
  position: { x: 1, y: 1 },
  parentGroupId: null,
};

const ALL = new Set(["a", "b", "n", "g1", "e1"]);

const edge = { id: "e1", source: "a", target: "b", data: {} } as WorkflowCanvasEdge;

function arrays(patch: Partial<LayoutArrays> = {}): LayoutArrays {
  return { nodes: [node("a", 0), node("b", 10)], edges: [edge], groups: [group], ...patch };
}

describe("applyLayout", () => {
  it("returns the same arrays when nothing differs", () => {
    const current = arrays();
    const result = applyLayout(captureLayout(current, ALL), current);
    expect(result.nodes).toBe(current.nodes);
    expect(result.edges).toBe(current.edges);
    expect(result.groups).toBe(current.groups);
  });

  it("restores positions, group positions and bend points", () => {
    const before = arrays();
    const after = arrays({
      nodes: [node("a", 99), before.nodes[1]],
      groups: [{ ...group, position: { x: 50, y: 50 } }],
      edges: [{ ...edge, data: { waypoints: [{ x: 5, y: 5 }] } }],
    });
    const result = applyLayout(captureLayout(before, ALL), after);
    expect(result.nodes[0].position).toEqual({ x: 0, y: 0 });
    expect(result.nodes[0].zIndex).toBe(FOREGROUND_Z_INDEX);
    expect(result.nodes[1]).toBe(before.nodes[1]);
    expect(result.groups[0].position).toEqual({ x: 1, y: 1 });
    expect(result.edges[0].data?.waypoints).toBeUndefined();
  });

  it("keeps configuration edits made after the capture", () => {
    const before = arrays();
    const edited = node("a", 99, {
      data: { kind: "get-config", title: "Renamed", pluginConfig: { command: "show ver" } },
    });
    const result = applyLayout(captureLayout(before, ALL), arrays({ nodes: [edited] }));
    expect(result.nodes[0].position.x).toBe(0);
    expect(result.nodes[0].data.title).toBe("Renamed");
    expect(result.nodes[0].data.pluginConfig).toEqual({ command: "show ver" });
  });

  it("ignores deleted nodes and keeps added ones", () => {
    const added = node("c", 7);
    const result = applyLayout(captureLayout(arrays(), ALL), arrays({ nodes: [added] }));
    expect(result.nodes).toEqual([added]);
  });

  it("does not place a node relative to a background that was deleted", () => {
    const before = arrays({ nodes: [node("a", 5, { parentId: "bg" })] });
    const current = arrays({ nodes: [node("a", 200)] });
    const result = applyLayout(captureLayout(before, ALL), current);
    expect(result.nodes).toBe(current.nodes);
  });

  it("restores the size of a resized decoration, including its config", () => {
    const note = (width: number) =>
      node("n", 0, {
        type: "noteNode",
        width,
        height: 100,
        data: { kind: "note", pluginConfig: { text: "t", width, height: 100 } },
      });
    const result = applyLayout(
      captureLayout(arrays({ nodes: [note(200)] }), ALL),
      arrays({ nodes: [note(400)] }),
    );
    expect(result.nodes[0].width).toBe(200);
    expect(result.nodes[0].data.pluginConfig).toEqual({ text: "t", width: 200, height: 100 });
  });

  it("restores the style size the config panel writes", () => {
    const note = (width: number) =>
      node("n", 0, { type: "noteNode", width, height: 100, style: { width, height: 100 } });
    const result = applyLayout(
      captureLayout(arrays({ nodes: [note(200)] }), ALL),
      arrays({ nodes: [note(400)] }),
    );
    expect(result.nodes[0].style).toEqual({ width: 200, height: 100 });
  });

  it("restores handle sides", () => {
    const before = arrays();
    const flipped = node("a", 0, {
      data: { kind: "get-config", title: "a", incomeHandleSide: "top" },
    });
    const result = applyLayout(captureLayout(before, ALL), arrays({ nodes: [flipped] }));
    expect(result.nodes[0].data.incomeHandleSide).toBeUndefined();
  });

  it("touches only the captured items", () => {
    const moved = arrays({ nodes: [node("a", 50), node("b", 60)] });
    const result = applyLayout(captureLayout(arrays(), new Set(["a"])), moved);
    expect(result.nodes.map((n) => n.position.x)).toEqual([0, 60]);
  });
});
