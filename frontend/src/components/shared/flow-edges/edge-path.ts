import { getBezierPath, getSmoothStepPath, type Node, type Position } from "@xyflow/react";

import {
  getSmartEdge,
  pathfindingTurnAStar,
  svgDrawSmoothStepLinePath,
} from "@/lib/smart-edge";

import type { EdgeStyle } from "./edge-style";

export interface EdgeEnds {
  sourceX: number;
  sourceY: number;
  targetX: number;
  targetY: number;
  sourcePosition: Position;
  targetPosition: Position;
}

interface PathExtras {
  /** What the "smart" style routes around. */
  obstacles?: Node[];
  /** Bend points of the "straight" style. */
  waypoints?: { x: number; y: number }[];
}

const SMART_EDGE_OPTIONS = {
  nodePadding: 20,
  gridRatio: 10,
  drawEdge: svgDrawSmoothStepLinePath(),
  // Orthogonal A* with a penalty per turn: fewest turns, corner points only
  // (the default diagonal A* returns every cell and draws a staircase).
  generatePath: pathfindingTurnAStar,
};

const NO_POINTS: { x: number; y: number }[] = [];

export interface EdgeGeometry {
  path: string;
  /** A point on the path, about half way: where a label can sit. */
  center: { x: number; y: number };
}

/** The SVG path of one edge in the chosen style, and its middle. */
export function edgeGeometry(
  style: EdgeStyle,
  ends: EdgeEnds,
  { obstacles = [], waypoints = NO_POINTS }: PathExtras = {},
): EdgeGeometry {
  const halfway = {
    x: (ends.sourceX + ends.targetX) / 2,
    y: (ends.sourceY + ends.targetY) / 2,
  };
  if (style === "straight") {
    const points = [
      { x: ends.sourceX, y: ends.sourceY },
      ...waypoints,
      { x: ends.targetX, y: ends.targetY },
    ];
    const path = points.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ");
    return { path, center: halfway };
  }
  if (style === "smart") {
    // A* around the obstacles; falls back to smoothstep when no path exists.
    const smart = getSmartEdge({ ...ends, nodes: obstacles, options: SMART_EDGE_OPTIONS });
    if (smart && !(smart instanceof Error)) {
      return {
        path: smart.svgPathString,
        center: { x: smart.edgeCenterX, y: smart.edgeCenterY },
      };
    }
  }
  const [path, x, y] =
    style === "bezier"
      ? getBezierPath(ends)
      : getSmoothStepPath(style === "step" ? { ...ends, borderRadius: 0 } : ends);
  return { path, center: { x, y } };
}

/** The SVG path alone. */
export function edgePath(style: EdgeStyle, ends: EdgeEnds, extras?: PathExtras): string {
  return edgeGeometry(style, ends, extras).path;
}
