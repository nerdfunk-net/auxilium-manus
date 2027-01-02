import { alignBoxes, type EdgeAlignment } from "@/components/shared/align/align-boxes";

import type { ProjectedCanvasNode } from "../types/workflow-canvas";
import { nodeHeight, nodeWidth, parentOffset } from "./canvas-coordinates";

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
  alignment: EdgeAlignment,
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

  const nextPositions = alignBoxes(positions, alignment);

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
