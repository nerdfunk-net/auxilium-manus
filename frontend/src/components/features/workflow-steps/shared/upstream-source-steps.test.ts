import { describe, expect, it } from "vitest";

import type {
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "@/components/features/workflows/types/workflow-canvas";

import { ancestorNodeIds, listUpstreamSourceSteps } from "./upstream-source-steps";

function node(id: string, kind: string, pluginConfig: Record<string, unknown> = {}) {
  return { id, data: { kind, title: id, pluginConfig } } as unknown as PersistedCanvasNode;
}

function edge(source: string, target: string) {
  return { id: `${source}-${target}`, source, target } as unknown as WorkflowCanvasEdge;
}

const NODES = [
  node("get", "get-device-configs"),
  node("render-up", "render-jinja-template", { output_key: "up_key" }),
  node("render-down", "render-jinja-template"),
  node("render-alone", "render-jinja-template"),
  node("update", "update-content"),
];
const EDGES = [
  edge("get", "render-up"),
  edge("render-up", "update"),
  edge("update", "render-down"),
];

describe("listUpstreamSourceSteps", () => {
  it("lists every render step when no edges are given", () => {
    const ids = listUpstreamSourceSteps(NODES, "rendered_template", "update").map((s) => s.nodeId);
    expect(ids).toEqual(["render-up", "render-down", "render-alone"]);
  });

  it("with edges lists only the render steps upstream of the step", () => {
    const steps = listUpstreamSourceSteps(NODES, "rendered_template", "update", EDGES);
    expect(steps.map((s) => s.nodeId)).toEqual(["render-up"]);
    expect(steps[0].outputKey).toBe("up_key");
  });

  it("finds ancestors through several hops and survives a cycle", () => {
    const edges = [edge("a", "b"), edge("b", "c"), edge("c", "a")];
    expect([...ancestorNodeIds(edges, "c")].sort()).toEqual(["a", "b", "c"]);
  });
});
