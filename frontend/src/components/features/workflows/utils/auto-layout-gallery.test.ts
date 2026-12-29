import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import type { ProjectedCanvasNode, WorkflowCanvasEdge } from "../types/workflow-canvas";
import { runAutoLayout } from "./auto-layout";

const GALLERY = resolve(process.cwd(), "../contributing-data/workflow-gallery");

function load(file: string) {
  const data = JSON.parse(readFileSync(resolve(GALLERY, file), "utf8"));
  const nodes = (data.canvas_nodes as ProjectedCanvasNode[])
    .filter((node) => node.type === "workflowNode" || node.type === "funnelNode")
    // Positions of parented steps are relative; the layout is tested flat.
    .map((node) => ({ ...node, parentId: undefined }));
  return { nodes, edges: data.canvas_edges as WorkflowCanvasEdge[] };
}

function size(node: ProjectedCanvasNode) {
  return { width: node.measured?.width ?? 320, height: node.measured?.height ?? 128 };
}

function overlaps(nodes: ProjectedCanvasNode[]): string[] {
  return nodes.flatMap((a, index) =>
    nodes.slice(index + 1).flatMap((b) => {
      const apartX =
        a.position.x + size(a).width <= b.position.x ||
        b.position.x + size(b).width <= a.position.x;
      const apartY =
        a.position.y + size(a).height <= b.position.y ||
        b.position.y + size(b).height <= a.position.y;
      return apartX || apartY ? [] : [`${a.id} / ${b.id}`];
    }),
  );
}

const files = readdirSync(GALLERY).filter((file) => file.endsWith(".json"));

describe.each(["top-down", "bottom-up", "snake", "auto"] as const)("%s on the gallery", (strategy) => {
  it.each(files)("leaves no steps on top of each other: %s", async (file) => {
    const { nodes, edges } = load(file);
    const result = await runAutoLayout(nodes, edges, strategy, null);
    expect(result.movedNodeIds).toHaveLength(nodes.length);
    expect(overlaps(result.nodes)).toEqual([]);
  });
});
