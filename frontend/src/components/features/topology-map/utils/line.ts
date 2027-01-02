/**
 * A line is kept as the box around it. A box as thin as a line is read as flat
 * (through its middle); any other is crossed by one of its diagonals.
 */
import type { Annotation } from "../types/annotations";
import type { Point } from "../types/topology-map";
import { LINE_THICKNESS, MIN_LENGTH } from "./annotations";

export type LineBox = Pick<
  Annotation,
  "x" | "y" | "width" | "height" | "rising"
>;

/** Left to right; upright lines from the top. */
export function lineEnds({ x, y, width, height, rising }: LineBox) {
  const ends = (a: Point, b: Point): [Point, Point] => [a, b];
  if (height <= LINE_THICKNESS) {
    const middle = y + height / 2;
    return ends({ x, y: middle }, { x: x + width, y: middle });
  }
  if (width <= LINE_THICKNESS) {
    const middle = x + width / 2;
    return ends({ x: middle, y }, { x: middle, y: y + height });
  }
  return rising
    ? ends({ x, y: y + height }, { x: x + width, y })
    : ends({ x, y }, { x: x + width, y: y + height });
}

const horizontal = (x: number, middle: number, length: number): LineBox => ({
  x,
  y: middle - LINE_THICKNESS / 2,
  width: length,
  height: LINE_THICKNESS,
  rising: false,
});

const vertical = (middle: number, y: number, length: number): LineBox => ({
  x: middle - LINE_THICKNESS / 2,
  y,
  width: LINE_THICKNESS,
  height: length,
  rising: false,
});

/** The line from the end that stays to the one being dragged; `null` if too short. */
export function lineBetween(fixed: Point, moved: Point): LineBox | null {
  const dx = Math.round(moved.x - fixed.x);
  const dy = Math.round(moved.y - fixed.y);
  if (Math.hypot(dx, dy) < MIN_LENGTH) return null;
  const x = Math.min(fixed.x, fixed.x + dx);
  const y = Math.min(fixed.y, fixed.y + dy);
  if (Math.abs(dy) <= LINE_THICKNESS) {
    return horizontal(x, fixed.y, Math.abs(dx));
  }
  if (Math.abs(dx) <= LINE_THICKNESS) {
    return vertical(fixed.x, y, Math.abs(dy));
  }
  return {
    x,
    y,
    width: Math.abs(dx),
    height: Math.abs(dy),
    rising: dx * dy < 0,
  };
}

/** The same line made flat or upright: same middle, same length. */
export function flatten(line: LineBox, upright: boolean): LineBox {
  const [a, b] = lineEnds(line);
  const length = Math.round(Math.hypot(b.x - a.x, b.y - a.y));
  const x = (a.x + b.x) / 2;
  const y = (a.y + b.y) / 2;
  return upright
    ? vertical(x, Math.round(y - length / 2), length)
    : horizontal(Math.round(x - length / 2), y, length);
}
