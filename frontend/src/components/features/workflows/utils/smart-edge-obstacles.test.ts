import type { InternalNode } from "@xyflow/react";
import { describe, expect, it } from "vitest";

import { toSmartEdgeObstacle } from "./smart-edge-obstacles";

function internal(overrides: Partial<InternalNode>): InternalNode {
  return {
    id: "n",
    type: "workflowNode",
    position: { x: 10, y: 20 },
    data: {},
    measured: {},
    internals: {
      positionAbsolute: { x: 10, y: 20 },
      z: 1,
      userNode: { id: "n", position: { x: 10, y: 20 }, data: {} },
      isParent: false,
    },
    ...overrides,
  } as InternalNode;
}

describe("toSmartEdgeObstacle", () => {
  it("uses the absolute position, not the parent-relative one", () => {
    const node = internal({
      position: { x: 5, y: 6 },
      internals: {
        positionAbsolute: { x: 205, y: 306 },
        z: 1,
        userNode: { id: "n", position: { x: 5, y: 6 }, data: {} },
        isParent: false,
      },
    });

    expect(toSmartEdgeObstacle(node).position).toEqual({ x: 205, y: 306 });
  });

  it("uses the measured size when there is one", () => {
    const node = internal({ measured: { width: 270, height: 110 }, width: 1, height: 1 });

    expect(toSmartEdgeObstacle(node).measured).toEqual({ width: 270, height: 110 });
  });

  it("falls back to width and height until the node is measured", () => {
    const node = internal({ measured: {}, width: 270, height: 110 });

    expect(toSmartEdgeObstacle(node).measured).toEqual({ width: 270, height: 110 });
  });

  it("does not carry the internals along and does not mutate the input", () => {
    const node = internal({ measured: { width: 10, height: 10 } });
    const before = JSON.stringify(node);

    const obstacle = toSmartEdgeObstacle(node);

    expect("internals" in obstacle).toBe(false);
    expect(JSON.stringify(node)).toBe(before);
  });
});
