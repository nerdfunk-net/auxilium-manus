import {
  type EdgeProps,
  type Node,
  Position,
  ReactFlowProvider,
} from "@xyflow/react";
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  EdgeStyle,
  WorkflowCanvasEdge,
} from "../../types/workflow-canvas";
import { WaypointEdge } from "./waypoint-edge";

// Lets one test force "no route found" without touching the real router.
const routing = vi.hoisted(() => ({ failNext: false }));

vi.mock("../../utils/smart-edge", async (importOriginal) => {
  const original =
    await importOriginal<typeof import("../../utils/smart-edge")>();
  return {
    ...original,
    getSmartEdge: ((...args: Parameters<typeof original.getSmartEdge>) =>
      routing.failNext
        ? new Error("no path")
        : original.getSmartEdge(...args)) as typeof original.getSmartEdge,
  };
});

afterEach(cleanup);

function box(
  id: string,
  type: string,
  x: number,
  y: number,
  w = 270,
  h = 110,
): Node {
  return {
    id,
    type,
    position: { x, y },
    width: w,
    height: h,
    measured: { width: w, height: h },
    data: {},
  };
}

// Left node, a blocking middle node, right node. The edge leaves the left node
// at y=55 and enters the right node at y=60, straight through the middle node.
const LEFT = box("left", "workflowNode", 0, 0);
const MIDDLE = box("middle", "workflowNode", 340, 0);
const RIGHT = box("right", "workflowNode", 680, 0);
const MIDDLE_BOTTOM = 110;

function edgePath(style: EdgeStyle, nodes: Node[]): string {
  const props = {
    id: "e1",
    source: "left",
    target: "right",
    sourceX: 270,
    sourceY: 55,
    targetX: 680,
    targetY: 60,
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    data: { edgeStyle: style },
    selected: false,
  } as unknown as EdgeProps<WorkflowCanvasEdge>;
  const { container } = render(
    <ReactFlowProvider initialNodes={nodes}>
      <svg>
        <WaypointEdge {...props} />
      </svg>
    </ReactFlowProvider>,
  );
  const d = container
    .querySelector("path.react-flow__edge-path")
    ?.getAttribute("d");
  cleanup();
  return d ?? "";
}

/** Every y value in an SVG path string (commands are single letters, coordinates "x,y" or "x y"). */
function yValues(d: string): number[] {
  const numbers = (d.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number);
  return numbers.filter((_, i) => i % 2 === 1);
}

describe("WaypointEdge smart style", () => {
  it("routes around a step that blocks the direct line", () => {
    const smooth = edgePath("smoothstep", [LEFT, MIDDLE, RIGHT]);
    const smart = edgePath("smart", [LEFT, MIDDLE, RIGHT]);

    expect(smart).not.toBe("");
    expect(smart).not.toBe(smooth);
    // The detour passes below (or above) the middle node, never through its box.
    const ys = yValues(smart);
    expect(ys.some((y) => y > MIDDLE_BOTTOM || y < 0)).toBe(true);
  });

  it("routes around a blocking step that sits inside a background", () => {
    // Same absolute box as MIDDLE (340, 0), but stored parent-relative under a
    // background at (200, -300), the way a step dropped on a background is saved.
    const background = box("bg", "backgroundNode", 200, -300, 700, 500);
    const child: Node = {
      ...box("middle", "workflowNode", 140, 300),
      parentId: "bg",
    };

    const flat = edgePath("smart", [LEFT, MIDDLE, RIGHT]);
    const nested = edgePath("smart", [background, child, LEFT, RIGHT]);

    expect(nested).toBe(flat);
  });

  it("does not treat group nodes as obstacles", () => {
    const group = box("group", "groupNode", 300, -40, 400, 200);
    const withGroup = edgePath("smart", [LEFT, group, RIGHT]);
    const withoutGroup = edgePath("smart", [LEFT, RIGHT]);

    expect(withGroup).toBe(withoutGroup);
  });

  it("falls back to the smoothstep path when no route is found", () => {
    const smooth = edgePath("smoothstep", [LEFT, MIDDLE, RIGHT]);
    routing.failNext = true;
    try {
      expect(edgePath("smart", [LEFT, MIDDLE, RIGHT])).toBe(smooth);
    } finally {
      routing.failNext = false;
    }
  });
});
