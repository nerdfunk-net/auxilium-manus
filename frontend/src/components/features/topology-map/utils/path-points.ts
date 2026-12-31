/**
 * An SVG path as a row of points, to find a place on a curve and its direction there. Pure.
 * Knows the absolute `M`, `L`, `Q` and `C` commands the line styles are drawn with.
 */
import type { Point } from "../types/topology-map";

/** Straight pieces per curve: closer than a pixel for lines of this size. */
const CURVE_STEPS = 24;
const NUMBERS_PER_COMMAND: Record<string, number> = { M: 2, L: 2, Q: 4, C: 6 };

function onCurve(controls: Point[], t: number): Point {
  if (controls.length === 1) return controls[0]!;
  return onCurve(
    controls.slice(1).map((next, i) => ({
      x: controls[i]!.x + (next.x - controls[i]!.x) * t,
      y: controls[i]!.y + (next.y - controls[i]!.y) * t,
    })),
    t,
  );
}

export function pathPoints(path: string): Point[] {
  const points: Point[] = [];
  for (const [, command, rest] of path.matchAll(/([MLQC])([^MLQC]*)/g)) {
    const values = (rest!.match(/-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?/g) ?? []).map(
      Number,
    );
    const size = NUMBERS_PER_COMMAND[command!]!;
    for (let start = 0; start + size <= values.length; start += size) {
      const given: Point[] = [];
      for (let i = start; i < start + size; i += 2)
        given.push({ x: values[i]!, y: values[i + 1]! });
      if (given.length === 1) {
        points.push(given[0]!);
        continue;
      }
      const controls = [points.at(-1) ?? given[0]!, ...given];
      for (let step = 1; step <= CURVE_STEPS; step += 1) {
        points.push(onCurve(controls, step / CURVE_STEPS));
      }
    }
  }
  return points;
}

const lengthOf = (from: Point, to: Point) =>
  Math.hypot(to.x - from.x, to.y - from.y);

export function pathLength(points: Point[]): number {
  return points
    .slice(1)
    .reduce((sum, point, i) => sum + lengthOf(points[i]!, point), 0);
}

/** The point `distance` along the line, and the unit vector the line runs in there. */
export function pointAt(
  points: Point[],
  distance: number,
): Point & { way: Point } {
  let left = Math.max(distance, 0);
  let way = { x: 1, y: 0 };
  for (let i = 1; i < points.length; i += 1) {
    const from = points[i - 1]!;
    const to = points[i]!;
    const length = lengthOf(from, to);
    if (length === 0) continue;
    way = { x: (to.x - from.x) / length, y: (to.y - from.y) / length };
    if (left <= length)
      return { x: from.x + way.x * left, y: from.y + way.y * left, way };
    left -= length;
  }
  return { ...points.at(-1)!, way };
}

/** The way the line runs at its piece nearest to `at`. */
export function wayNear(points: Point[], at: Point): Point {
  let nearest = { distance: Infinity, way: { x: 1, y: 0 } };
  for (let i = 1; i < points.length; i += 1) {
    const from = points[i - 1]!;
    const to = points[i]!;
    const length = lengthOf(from, to);
    if (length === 0) continue;
    const way = { x: (to.x - from.x) / length, y: (to.y - from.y) / length };
    const along = (at.x - from.x) * way.x + (at.y - from.y) * way.y;
    const part = Math.min(Math.max(along, 0), length);
    const distance = lengthOf(
      { x: from.x + way.x * part, y: from.y + way.y * part },
      at,
    );
    if (distance < nearest.distance) nearest = { distance, way };
  }
  return nearest.way;
}
