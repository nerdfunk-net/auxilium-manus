import { alignBoxes, type EdgeAlignment } from "@/components/shared/align/align-boxes";

import type { ProjectedCanvasNode } from "../types/workflow-canvas";
import { nodeHeight, nodeWidth, parentOffset } from "./canvas-coordinates";

export type NodeAlignment =
  | EdgeAlignment
  | "distribute-horizontal"
  | "distribute-vertical";

function selectedNodes(
  nodes: ProjectedCanvasNode[],
  nodeIds: string[],
): ProjectedCanvasNode[] {
  const idSet = new Set(nodeIds);
  return nodes.filter((node) => idSet.has(node.id));
}

export function alignCanvasNodes(
  nodes: ProjectedCanvasNode[],
  nodeIds: string[],
  alignment: NodeAlignment,
): ProjectedCanvasNode[] {
  const targets = selectedNodes(nodes, nodeIds);
  if (targets.length < 2) {
    return nodes;
  }

  const nodesById = new Map(nodes.map((node) => [node.id, node]));
  const offsetById = new Map(
    targets.map((node) => [node.id, parentOffset(node, nodesById)]),
  );

  // Absolute (canvas-space) positions, so parented and un-parented nodes align correctly.
  const positions = targets.map((node) => {
    const offset = offsetById.get(node.id)!;
    return {
      id: node.id,
      x: node.position.x + offset.x,
      y: node.position.y + offset.y,
      width: nodeWidth(node),
      height: nodeHeight(node),
    };
  });

  let nextPositions = new Map<string, { x: number; y: number }>();

  switch (alignment) {
    case "distribute-horizontal": {
      if (positions.length < 3) {
        return nodes;
      }
      const sorted = [...positions].sort((left, right) => left.x - right.x);
      const first = sorted[0];
      const last = sorted[sorted.length - 1];
      const span = last.x - first.x;
      const step = span / (sorted.length - 1);
      sorted.forEach((item, index) => {
        nextPositions.set(item.id, { x: first.x + step * index, y: item.y });
      });
      break;
    }
    case "distribute-vertical": {
      if (positions.length < 3) {
        return nodes;
      }
      const sorted = [...positions].sort((left, right) => left.y - right.y);
      const first = sorted[0];
      const last = sorted[sorted.length - 1];
      const span = last.y - first.y;
      const step = span / (sorted.length - 1);
      sorted.forEach((item, index) => {
        nextPositions.set(item.id, { x: item.x, y: first.y + step * index });
      });
      break;
    }
    default:
      nextPositions = alignBoxes(positions, alignment);
  }

  if (nextPositions.size === 0) {
    return nodes;
  }

  return nodes.map((node) => {
    const nextPosition = nextPositions.get(node.id);
    if (!nextPosition) {
      return node;
    }
    // Undo the parent offset applied above, converting back to the node's own coordinate space.
    const offset = offsetById.get(node.id) ?? { x: 0, y: 0 };
    return {
      ...node,
      position: { x: nextPosition.x - offset.x, y: nextPosition.y - offset.y },
    };
  });
}
