import type { InternalNode, Node } from "@xyflow/react";

/**
 * Turns a React Flow internal node into the plain node the vendored smart-edge
 * router reads (`utils/smart-edge`). The router places an obstacle at
 * `node.position` and sizes it from `node.measured`, so it needs:
 *
 * - the absolute position: a step on a background is stored parent-relative,
 *   and `useNodes()` returns that stored position (the router would then put the
 *   obstacle near the parent's origin while the edge ends sit at the real place);
 * - a size before the first measurement has been written back, from the
 *   node's own `width` / `height`, instead of a 1x1 box.
 *
 * The conversion lives here so the vendored files stay a copy of upstream.
 */
export function toSmartEdgeObstacle(node: InternalNode): Node {
  const { internals, measured, ...rest } = node;
  return {
    ...rest,
    position: internals.positionAbsolute,
    measured: {
      width: measured.width ?? node.width,
      height: measured.height ?? node.height,
    },
  };
}
