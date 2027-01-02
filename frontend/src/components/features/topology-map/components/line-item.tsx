"use client";

import { useReactFlow } from "@xyflow/react";
import { type PointerEvent, useRef } from "react";

import { SNAP_GRID } from "@/components/shared/canvas-grid";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Annotation } from "../types/annotations";
import type { Point } from "../types/topology-map";
import { DASHES, screenInk } from "../utils/colors";
import { type LineBox, lineBetween, lineEnds } from "../utils/line";

interface LineItemProps {
  annotation: Annotation;
  selected: boolean;
  onReshape: (box: LineBox) => void;
}

const toGrid = ({ x, y }: Point): Point => ({
  x: Math.round(x / SNAP_GRID[0]) * SNAP_GRID[0],
  y: Math.round(y / SNAP_GRID[1]) * SNAP_GRID[1],
});

interface EndHandleProps {
  label: string;
  at: Point;
  /** The other end of the line, which stays where it is. */
  other: Point;
  onReshape: (box: LineBox) => void;
}

function EndHandle({ label, at, other, onReshape }: EndHandleProps) {
  const { screenToFlowPosition } = useReactFlow();
  const snap = useTopologyMapStore((state) => state.snapToGrid);
  // Kept from the start of the drag: which end is which may change on the way.
  const fixed = useRef<Point | null>(null);

  const drag = (event: PointerEvent) => {
    if (!fixed.current) return;
    const to = screenToFlowPosition({ x: event.clientX, y: event.clientY });
    const box = lineBetween(fixed.current, snap ? toGrid(to) : to);
    if (box) onReshape(box);
  };
  const stop = () => {
    fixed.current = null;
  };

  return (
    <div
      aria-label={label}
      role="button"
      tabIndex={-1}
      // Neither drags the whole line nor pans the map.
      className="nodrag nopan absolute size-2.5 -translate-x-1/2 -translate-y-1/2 cursor-crosshair touch-none rounded-full border border-primary! bg-background"
      style={{ left: at.x, top: at.y, pointerEvents: "all" }}
      onPointerDown={(event) => {
        event.stopPropagation();
        event.currentTarget.setPointerCapture(event.pointerId);
        fixed.current = other;
      }}
      onPointerMove={drag}
      onPointerUp={stop}
      onPointerCancel={stop}
    />
  );
}

/** A line at any angle: grabbed along itself to move it, by an end to turn or stretch it. */
export function LineItem({ annotation, selected, onReshape }: LineItemProps) {
  const ends = lineEnds(annotation);
  const [a, b] = ends.map((end) => ({
    x: end.x - annotation.x,
    y: end.y - annotation.y,
  })) as [Point, Point];
  const path = `M ${a.x} ${a.y} L ${b.x} ${b.y}`;

  return (
    <>
      <svg className="size-full overflow-visible">
        {/* Wide and unseen: what can be grabbed. */}
        <path
          d={path}
          fill="none"
          stroke="transparent"
          strokeWidth={12}
          className="cursor-move"
          style={{ pointerEvents: "stroke" }}
        />
        {selected ? (
          <path d={path} className="stroke-primary/20" strokeWidth={8} />
        ) : null}
        <path
          d={path}
          fill="none"
          stroke={screenInk(annotation.color)}
          strokeWidth={2}
          strokeDasharray={DASHES[annotation.line] || undefined}
        />
      </svg>
      {selected ? (
        <>
          <EndHandle
            label="Start of line"
            at={a}
            other={ends[1]}
            onReshape={onReshape}
          />
          <EndHandle
            label="End of line"
            at={b}
            other={ends[0]}
            onReshape={onReshape}
          />
        </>
      ) : null}
    </>
  );
}
