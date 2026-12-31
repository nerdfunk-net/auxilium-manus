import type { DiagramLink, Point } from "../types/topology-map";

export const LABEL_HEIGHT = 22;
/** What each further row adds. */
export const ROW_HEIGHT = 16;
const CHAR_WIDTH = 6.8;
const LABEL_PADDING = 16;
/** Room kept between two labels. */
const LABEL_GAP = 2;

export interface Size {
  width: number;
  height: number;
}

export function labelSize(text: string): Size {
  const rows = text.split("\n");
  const longest = Math.max(...rows.map((row) => row.length));
  return {
    width: Math.ceil(longest * CHAR_WIDTH) + LABEL_PADDING,
    height: LABEL_HEIGHT + (rows.length - 1) * ROW_HEIGHT,
  };
}

/**
 * The one label of a link, so that each port name is on the side of its own device: `way` is how
 * the line runs under the label, from the first device to the second, and `angle` how far the
 * text is turned. A level label on an upright line has its ports above each other, else both
 * would be as near to either device.
 */
export function middleText(
  link: DiagramLink,
  way: Point,
  angle: number,
): string {
  const ports = [link.a_label, link.b_label];
  const stacked = angle === 0 && Math.abs(way.y) > Math.abs(way.x);
  const radians = (angle * Math.PI) / 180;
  const along = stacked
    ? way.y
    : way.x * Math.cos(radians) + way.y * Math.sin(radians);
  if (along < 0) ports.reverse();
  return ports.filter(Boolean).join(stacked ? "\n" : " - ");
}

/** A place a label may take: its centre and how far it is turned, in degrees. */
export interface Spot extends Point {
  angle: number;
  /** Of a label whose text depends on where it is. */
  text?: string;
}

/** The turn of a label that runs from `from` to `to`: never upside down, downwards if vertical. */
export function angleAlong(from: Point, to: Point): number {
  const degrees = (Math.atan2(to.y - from.y, to.x - from.x) * 180) / Math.PI;
  if (degrees > 90) return degrees - 180;
  return degrees <= -90 ? degrees + 180 : degrees;
}

/** The room a turned label takes. */
function bounds({ width, height }: Size, angle: number): Size {
  const radians = (angle * Math.PI) / 180;
  const cos = Math.abs(Math.cos(radians));
  const sin = Math.abs(Math.sin(radians));
  return {
    width: width * cos + height * sin,
    height: width * sin + height * cos,
  };
}

/** The room of a candidate: its own text's, where it has one. */
export const sizeOf = (spot: Spot, size: Size) =>
  spot.text ? labelSize(spot.text) : size;

type Wanted = { candidates: Spot[]; size: Size };

const ROUNDS = 6;

/**
 * Places the labels one by one in `order`: each at the first of its candidates that is free, else
 * the first candidate moved down until it is (those are `stuck`).
 */
function attempt(labels: Wanted[], order: number[]) {
  const taken: (Point & Size)[] = [];
  const spots: Spot[] = [];
  const stuck: number[] = [];
  const free = (at: Point, size: Size) =>
    !taken.some(
      (other) =>
        Math.abs(other.x - at.x) < (other.width + size.width) / 2 + LABEL_GAP &&
        Math.abs(other.y - at.y) < (other.height + size.height) / 2 + LABEL_GAP,
    );
  for (const index of order) {
    const { candidates, size } = labels[index]!;
    let spot = candidates.find((candidate) =>
      free(candidate, bounds(sizeOf(candidate, size), candidate.angle)),
    );
    if (!spot) {
      stuck.push(index);
      spot = candidates[0]!;
      const needed = bounds(sizeOf(spot, size), spot.angle);
      while (!free(spot, needed))
        spot = { ...spot, y: spot.y + needed.height + LABEL_GAP };
    }
    taken.push({
      x: spot.x,
      y: spot.y,
      ...bounds(sizeOf(spot, size), spot.angle),
    });
    spots[index] = spot;
  }
  return { spots, stuck };
}

/**
 * One place for each label. A label that found no room is placed earlier in the next round, so
 * that one with more places to go makes way for it. The round with the fewest stuck labels wins.
 */
export function placeLabels(labels: Wanted[]): Spot[] {
  let order = labels.map((_label, index) => index);
  let best = attempt(labels, order);
  let last = best;
  for (let round = 1; round < ROUNDS && last.stuck.length > 0; round += 1) {
    const first = new Set(last.stuck);
    order = [...last.stuck, ...order.filter((index) => !first.has(index))];
    last = attempt(labels, order);
    if (last.stuck.length < best.stuck.length) best = last;
  }
  return best.spots;
}
