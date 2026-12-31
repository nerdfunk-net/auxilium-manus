import { Position } from "@xyflow/react";

import { edgeGeometry } from "@/components/shared/flow-edges/edge-path";
import type { EdgeStyle } from "@/components/shared/flow-edges/edge-style";

import type { ResolvedLinkStyle } from "../types/styles";
import type { DiagramLink, Point } from "../types/topology-map";
import {
  angleAlong,
  LABEL_HEIGHT,
  labelSize,
  middleText,
  placeLabels,
  type Size,
  sizeOf,
  type Spot,
} from "./labels";
import { pathLength, pathPoints, pointAt, wayNear } from "./path-points";

export const NODE_WIDTH = 180;
export const NODE_HEIGHT = 44;
const LABEL_CLEARANCE = 8;

// A type, not an interface: React Flow wants edge data that is a record.
export type LinkShape = {
  path: string;
  labels: { at: Point; angle: number; text: string }[];
};

interface End extends Point {
  side: Position;
  /** Place of this link among those on the same side of the device, and how many there are. */
  index: number;
  count: number;
}

const NORMAL: Record<Position, Point> = {
  [Position.Left]: { x: -1, y: 0 },
  [Position.Right]: { x: 1, y: 0 },
  [Position.Top]: { x: 0, y: -1 },
  [Position.Bottom]: { x: 0, y: 1 },
};

const OPPOSITE: Record<Position, Position> = {
  [Position.Left]: Position.Right,
  [Position.Right]: Position.Left,
  [Position.Top]: Position.Bottom,
  [Position.Bottom]: Position.Top,
};

/** The side of the device at `from` that faces the one at `to`, by the direction of the map. */
function facing(from: Point, to: Point, direction: "LR" | "TD"): Position {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const sideways =
    direction === "LR"
      ? Math.abs(dx) > NODE_WIDTH
      : Math.abs(dy) <= NODE_HEIGHT;
  if (sideways) return dx > 0 ? Position.Right : Position.Left;
  return dy > 0 ? Position.Bottom : Position.Top;
}

/**
 * Where each link leaves its two devices. The links of one side are spread along it in the
 * order of the devices they lead to, so that they neither start in one point nor cross there.
 */
function linkEnds(
  links: DiagramLink[],
  corners: Map<string, Point>,
  direction: "LR" | "TD",
): [End, End][] {
  const sides = new Map<
    string,
    { link: number; end: 0 | 1; order: number }[]
  >();
  const facings = links.map((link, index) => {
    const a = corners.get(link.a_id)!;
    const b = corners.get(link.b_id)!;
    const side = facing(a, b, direction);
    const pair = [side, OPPOSITE[side]] as const;
    const along = (p: Point) =>
      side === Position.Left || side === Position.Right ? p.y : p.x;
    [link.a_id, link.b_id].forEach((id, end) => {
      const key = `${id} ${pair[end]}`;
      const entry = {
        link: index,
        end: end as 0 | 1,
        order: along(end === 0 ? b : a),
      };
      sides.set(key, [...(sides.get(key) ?? []), entry]);
    });
    return pair;
  });

  const ends = links.map(() => [] as unknown as [End, End]);
  for (const entries of sides.values()) {
    entries.sort((x, y) => x.order - y.order || x.link - y.link);
    entries.forEach(({ link, end }, index) => {
      const corner = corners.get(
        end === 0 ? links[link]!.a_id : links[link]!.b_id,
      )!;
      const side = facings[link]![end];
      const part = (index + 1) / (entries.length + 1);
      const flat = side === Position.Left || side === Position.Right;
      ends[link]![end] = {
        x:
          corner.x +
          (flat
            ? side === Position.Right
              ? NODE_WIDTH
              : 0
            : NODE_WIDTH * part),
        y:
          corner.y +
          (flat
            ? NODE_HEIGHT * part
            : side === Position.Bottom
              ? NODE_HEIGHT
              : 0),
        side,
        index,
        count: entries.length,
      };
    });
  }
  return ends;
}

/** A label centred on the line, `distance` from its start. */
function spotOnPath(points: Point[], distance: number, turn: boolean): Spot {
  const { x, y, way } = pointAt(points, distance);
  return { x, y, angle: turn ? angleAlong({ x: 0, y: 0 }, way) : 0 };
}

const isFlat = (end: End) =>
  end.side === Position.Left || end.side === Position.Right;

/** How far along its line a label moves per try. */
const PORT_STEP = 8;
/** Places for one label per link, as parts of the line, from the middle outwards. */
const MIDDLE_PARTS = [
  0.5, 0.56, 0.44, 0.62, 0.38, 0.68, 0.32, 0.74, 0.26, 0.8, 0.2,
];

/**
 * Where the port name of a device may sit, best first: next to the device, then step by step
 * along the line, never past its middle, so that it stays nearer its own device.
 * `points` starts at that device.
 */
function portCandidates(points: Point[], size: Size, turn: boolean): Spot[] {
  const total = pathLength(points);
  const first = spotOnPath(points, 0, turn);
  // The label's extent along the line: its length unless it stands level on an upright piece.
  const upright = Math.abs(pointAt(points, 0).way.y) > 0.99;
  const length = upright && !turn ? size.height : size.width;
  const near = Math.min(length / 2 + LABEL_CLEARANCE, total * 0.45);
  if (total === 0) return [first];
  const tries = Math.floor(Math.max(total / 2 - near, 0) / PORT_STEP) + 1;
  return Array.from({ length: tries }, (_, i) =>
    spotOnPath(points, near + i * PORT_STEP, turn),
  );
}

/** Without the places that would cover a device; the first stays if none is left. */
function clearOfDevices(spots: Spot[], size: Size, corners: Point[]): Spot[] {
  const clear = spots.filter((spot) => {
    const room = sizeOf(spot, size);
    const radians = (spot.angle * Math.PI) / 180;
    const cos = Math.abs(Math.cos(radians));
    const sin = Math.abs(Math.sin(radians));
    const width = room.width * cos + room.height * sin;
    const height = room.width * sin + room.height * cos;
    return corners.every(
      (corner) =>
        Math.abs(corner.x + NODE_WIDTH / 2 - spot.x) >=
          (NODE_WIDTH + width) / 2 ||
        Math.abs(corner.y + NODE_HEIGHT / 2 - spot.y) >=
          (NODE_HEIGHT + height) / 2,
    );
  });
  return clear.length > 0 ? clear : spots.slice(0, 1);
}

/**
 * Where the one label of a link may sit, best first. Elbow lines end in a straight piece at
 * each device; the label prefers the one with fewer neighbouring links.
 */
function middlePlaces(
  a: End,
  b: End,
  center: Point,
  style: EdgeStyle,
  points: Point[],
): Point[] {
  const total = pathLength(points);
  const stepped = MIDDLE_PARTS.map((part) => pointAt(points, total * part));
  if (style !== "step" && style !== "smoothstep") return stepped;
  const flat = isFlat(a);
  const gap = Math.abs(flat ? b.x - a.x : b.y - a.y);
  // Clear of the device, and not beyond the bend in the middle of the gap.
  const length = flat ? labelSize("Eth0/0 - Eth0/0").width : LABEL_HEIGHT;
  const distance = Math.min(
    Math.max(gap / 4, length / 2 + LABEL_CLEARANCE),
    gap / 2,
  );
  const beside = (end: End) => ({
    x: end.x + NORMAL[end.side].x * distance,
    y: end.y + NORMAL[end.side].y * distance,
  });
  const [first, second] = b.count <= a.count ? [b, a] : [a, b];
  // The middle of an elbow runs across the two end pieces.
  return [beside(first), beside(second), center, ...stepped];
}

/** Each place with the turn and the text the line asks for there. */
function middleCandidates(
  link: DiagramLink,
  places: Point[],
  points: Point[],
  turn: boolean,
): Spot[] {
  return places.map(({ x, y }) => {
    const way = wayNear(points, { x, y });
    const angle = turn ? angleAlong({ x: 0, y: 0 }, way) : 0;
    return { x, y, angle, text: middleText(link, way, angle) };
  });
}

/** What a link says about its labels. */
export type LabelLook = Pick<
  ResolvedLinkStyle,
  "labels" | "shape" | "direction" | "aDirection" | "bDirection"
>;

export interface LinkOptions {
  direction: "LR" | "TD";
  /** In the order of the links. */
  looks: LabelLook[];
}

/** The line and the labels of every link, for devices given by their top-left corners. */
export function linkShapes(
  links: DiagramLink[],
  corners: Map<string, Point>,
  { direction, looks }: LinkOptions,
): LinkShape[] {
  // Only the smart style looks at them.
  const obstacles = [...corners].map(([id, position]) => ({
    id,
    position,
    data: {},
    measured: { width: NODE_WIDTH, height: NODE_HEIGHT },
  }));
  const drawn = linkEnds(links, corners, direction).map(([a, b], index) => ({
    a,
    b,
    ...edgeGeometry(
      looks[index]!.shape,
      {
        sourceX: a.x,
        sourceY: a.y,
        sourcePosition: a.side,
        targetX: b.x,
        targetY: b.y,
        targetPosition: b.side,
      },
      { obstacles },
    ),
  }));
  // Every label of the map is placed in one go, so that none lands on another.
  const wanted = drawn.flatMap(({ a, b, center, path }, index) => {
    const style = looks[index]!.shape;
    const points = pathPoints(path);
    const link = links[index]!;
    const look = looks[index]!;
    if (look.labels === "none") return [];
    if (look.labels === "two") {
      return [
        {
          text: link.a_label,
          written: look.aDirection,
          run: points,
        },
        {
          text: link.b_label,
          written: look.bDirection,
          run: [...points].reverse(),
        },
      ].flatMap(({ text, written, run }) => {
        if (!text) return [];
        const size = labelSize(text);
        const candidates = portCandidates(run, size, written === "along");
        return [{ index, text, size, candidates }];
      });
    }
    if (!link.a_label && !link.b_label) return [];
    const places = middlePlaces(a, b, center, style, points);
    const candidates = middleCandidates(
      link,
      places,
      points,
      look.direction === "along",
    );
    const { text } = candidates[0]!;
    return [{ index, text: text!, size: labelSize(text!), candidates }];
  });
  const taken = [...corners.values()];
  const spots = placeLabels(
    wanted.map((label) => ({
      ...label,
      candidates: clearOfDevices(label.candidates, label.size, taken),
    })),
  );
  return drawn.map(({ path }, index) => ({
    path,
    labels: wanted.flatMap((label, position) => {
      if (label.index !== index) return [];
      const { x, y, angle, text = label.text } = spots[position]!;
      return [{ at: { x, y }, angle, text }];
    }),
  }));
}
