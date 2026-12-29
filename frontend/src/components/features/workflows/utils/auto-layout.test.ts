import { describe, expect, it } from "vitest";

import type {
  BackgroundCanvasNode,
  FunnelCanvasNode,
  GroupCanvasNode,
  LabelCanvasNode,
  WorkflowCanvasEdge,
  WorkflowCanvasNode,
} from "../types/workflow-canvas";
import { applyPositions, buildElkGraph, runAutoLayout } from "./auto-layout";

function step(
  id: string,
  overrides: Partial<WorkflowCanvasNode["data"]> = {},
  position = { x: 0, y: 0 },
): WorkflowCanvasNode {
  return {
    id,
    type: "workflowNode",
    position,
    width: 320,
    height: 128,
    measured: { width: 320, height: 128 },
    data: {
      kind: "run-command",
      title: id,
      description: "",
      outcomes: [{ name: "success" }],
      ...overrides,
    },
  };
}

function funnel(
  id: string,
  overrides: Partial<FunnelCanvasNode["data"]> = {},
  position = { x: 0, y: 0 },
): FunnelCanvasNode {
  return {
    id,
    type: "funnelNode",
    position,
    width: 40,
    height: 40,
    measured: { width: 40, height: 40 },
    data: {
      kind: "funnel",
      title: id,
      description: "",
      ...overrides,
    },
  };
}

function background(id: string, position = { x: 0, y: 0 }): BackgroundCanvasNode {
  return {
    id,
    type: "backgroundNode",
    position,
    width: 480,
    height: 320,
    data: { kind: "background", title: id, description: "" },
  };
}

function label(id: string, position = { x: 0, y: 0 }): LabelCanvasNode {
  return {
    id,
    type: "labelNode",
    position,
    data: { kind: "label", title: id, description: "" },
  };
}

function group(id: string, position = { x: 0, y: 0 }): GroupCanvasNode {
  return {
    id,
    type: "groupNode",
    position,
    width: 320,
    height: 128,
    measured: { width: 320, height: 128 },
    data: { kind: "__canvas-group__", title: id, memberCount: 2, groupId: id, inputPorts: [], outputPorts: [] },
  };
}

function edge(
  id: string,
  source: string,
  target: string,
  sourceHandle: string | undefined = "success",
  targetHandle: string | undefined = "input",
): WorkflowCanvasEdge {
  return { id, source, target, sourceHandle, targetHandle, type: "waypoint" };
}

describe("buildElkGraph", () => {
  it("excludes label/background decorations from the graph entirely", () => {
    const a = step("a");
    const b = step("b", { requires: ["identity"] });
    const nodes = [a, b, label("l1"), background("bg1")];
    const edges = [edge("e1", "a", "b")];

    const { graph, movableNodeIds } = buildElkGraph(nodes, edges, {
      strategy: "auto",
      selectedNodeIds: null,
    });

    expect(graph.children?.map((c) => c.id).sort()).toEqual(["a", "b"]);
    expect(movableNodeIds).toEqual(new Set(["a", "b"]));
  });

  it("gives a funnel exactly input/output ports regardless of stale outcomes/requires data", () => {
    const f = funnel("f1", {
      // Stale leftover from before this node became a funnel.
      outcomes: [{ name: "success" }, { name: "failure" }],
      requires: ["identity"],
    });
    const { graph } = buildElkGraph([f], [], { strategy: "auto", selectedNodeIds: null });

    const node = graph.children?.find((c) => c.id === "f1");
    expect(node?.ports?.map((p) => p.id)).toEqual(["f1__input", "f1__output"]);
  });

  it("omits the workflowNode target port when requires is empty, keeps one source port per outcome", () => {
    const a = step("a", { requires: [], outcomes: [{ name: "success" }, { name: "failure" }] });
    const { graph } = buildElkGraph([a], [], { strategy: "auto", selectedNodeIds: null });

    const node = graph.children?.find((c) => c.id === "a");
    expect(node?.ports?.map((p) => p.id)).toEqual(["a__success", "a__failure"]);
    expect(node?.layoutOptions?.["elk.portConstraints"]).toBe("FIXED_ORDER");
  });

  it("gives the group node a target port only when its entry step requires something", () => {
    const withoutRequires = group("g1");
    const { graph: g1 } = buildElkGraph([withoutRequires], [], {
      strategy: "auto",
      selectedNodeIds: null,
    });
    expect(g1.children?.[0].ports?.map((p) => p.id)).toEqual(["g1__success"]);

    const withRequires: GroupCanvasNode = {
      ...group("g2"),
      data: {
        ...withoutRequires.data,
        groupId: "g2",
        requires: ["identity"],
      },
    };
    const { graph: g2 } = buildElkGraph([withRequires], [], {
      strategy: "auto",
      selectedNodeIds: null,
    });
    expect(g2.children?.[0].ports?.map((p) => p.id)).toEqual(["g2__input", "g2__success"]);
  });

  it("lays auto out rightwards with ports on the sides it will set", () => {
    const a = step("a", { requires: ["identity"], incomeHandleSide: "right" });
    const { graph } = buildElkGraph([a], [], { strategy: "auto", selectedNodeIds: null });
    expect(graph.layoutOptions?.["elk.direction"]).toBe("RIGHT");
    expect(graph.children?.[0].ports?.map((p) => p.layoutOptions?.["elk.port.side"])).toEqual([
      "WEST",
      "EAST",
    ]);
  });

  it.each([
    ["top-down", "DOWN"],
    ["bottom-up", "UP"],
  ] as const)("lays %s out %s without ports, so columns stay straight", (strategy, direction) => {
    const a = step("a", { requires: ["identity"] });
    const { graph } = buildElkGraph([a], [], { strategy, selectedNodeIds: null });
    expect(graph.layoutOptions?.["elk.direction"]).toBe(direction);
    expect(graph.children?.[0].ports).toEqual([]);
  });

  it("pins unselected neighbors of a selection as fixed-position anchors, excluded from movableNodeIds", () => {
    const a = step("a", {}, { x: 0, y: 0 });
    const b = step("b", { requires: ["identity"] }, { x: 400, y: 0 });
    const c = step(
      "c",
      { requires: ["identity"] },
      { x: 800, y: 0 },
    );
    const nodes = [a, b, c];
    const edges = [edge("e1", "a", "b"), edge("e2", "b", "c")];

    const { graph, movableNodeIds } = buildElkGraph(nodes, edges, {
      strategy: "auto",
      selectedNodeIds: ["b"],
    });

    expect(movableNodeIds).toEqual(new Set(["b"]));
    const ids = graph.children?.map((c) => c.id).sort();
    expect(ids).toEqual(["a", "b", "c"]);

    const pinnedA = graph.children?.find((c) => c.id === "a");
    const pinnedC = graph.children?.find((c) => c.id === "c");
    expect(pinnedA).toMatchObject({ x: 0, y: 0 });
    expect(pinnedC).toMatchObject({ x: 800, y: 0 });
    expect(graph.layoutOptions?.["elk.interactiveLayout"]).toBe("true");
  });

  it("drops edges between two pinned (unselected) neighbors", () => {
    const a = step("a", {}, { x: 0, y: 0 });
    const b = step("b", { requires: ["identity"] }, { x: 400, y: 0 });
    const c = step(
      "c",
      { requires: ["identity"] },
      { x: 800, y: 0 },
    );
    const selected = step(
      "sel",
      { requires: ["identity"] },
      { x: 1200, y: 0 },
    );
    // a -> b -> c is entirely outside the selection except b -> sel.
    const edges = [edge("e1", "a", "b"), edge("e2", "b", "c"), edge("e3", "b", "sel")];

    const { graph } = buildElkGraph([a, b, c, selected], edges, {
      strategy: "auto",
      selectedNodeIds: ["sel"],
    });

    expect(graph.edges?.map((e) => e.id).sort()).toEqual(["e3"]);
  });
});

describe("applyPositions", () => {
  it("writes back only the listed nodes, leaving others untouched", () => {
    const nodes = [step("a"), step("b", {}, { x: 999, y: 999 })];
    const result = applyPositions(nodes, new Map([["a", { x: 111, y: 222 }]]));
    expect(result.map((n) => n.position)).toEqual([
      { x: 111, y: 222 },
      { x: 999, y: 999 },
    ]);
  });

  it("converts an absolute position back to parent-relative for a parented node", () => {
    const bg = background("bg1", { x: 100, y: 100 });
    const child: WorkflowCanvasNode = { ...step("child"), parentId: "bg1" };
    const result = applyPositions([bg, child], new Map([["child", { x: 150, y: 150 }]]));
    expect(result[1].position).toEqual({ x: 50, y: 50 });
  });
});

describe("runAutoLayout", () => {
  const nodes = [
    step("a", {}, { x: 500, y: 300 }),
    step("b", { requires: ["identity"] }, { x: 900, y: 700 }),
  ];
  const edges = [edge("e1", "a", "b")];

  it.each(["top-down", "bottom-up", "snake", "auto"] as const)(
    "keeps the top-left corner and reports handle sides (%s)",
    async (strategy) => {
      const result = await runAutoLayout(nodes, edges, strategy, null);
      expect(Math.min(...result.nodes.map((n) => n.position.x))).toBeCloseTo(500);
      expect(Math.min(...result.nodes.map((n) => n.position.y))).toBeCloseTo(300);
      expect([...result.sidesById.keys()].sort()).toEqual(["a", "b"]);
    },
  );

  it.each(["top-down", "bottom-up"] as const)(
    "keeps a chain in one straight column (%s)",
    async (strategy) => {
      const outcomes = [{ name: "success" }, { name: "failure" }];
      const chain = ["a", "b", "c"].map((id) => step(id, { requires: ["identity"], outcomes }));
      const links = [edge("e1", "a", "b"), edge("e2", "b", "c")];
      const result = await runAutoLayout(chain, links, strategy, null);
      expect(new Set(result.nodes.map((n) => Math.round(n.position.x))).size).toBe(1);
    },
  );

  it("puts the target above the source when laying out bottom up", async () => {
    const { nodes: laid } = await runAutoLayout(nodes, edges, "bottom-up", null);
    expect(laid[1].position.y).toBeLessThan(laid[0].position.y);
  });

  it("does nothing for a selection of one", async () => {
    const result = await runAutoLayout(nodes, edges, "snake", ["a"]);
    expect(result.movedNodeIds).toEqual([]);
  });
});
