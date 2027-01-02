/** The layout templates: which function goes into which row, and where each device then sits. */
import type { Annotation, AnnotationKind } from "../types/annotations";
import type { AppliedLayout, TemplateId } from "../types/layout";
import type { Diagram, Point, Positions } from "../types/topology-map";
import { LINE_THICKNESS, newAnnotation } from "./annotations";
import { NODE_HEIGHT, NODE_WIDTH } from "./geometry";
import { nodeKeys } from "./layout";

export interface Template {
  id: TemplateId;
  category: "campus" | "datacenter";
  name: string;
  description: string;
  /** The named rows, top to bottom. */
  tiers: { label: string; functions: string[] }[];
  /**
   * Where a device of another function goes: next to its neighbour (`near`), or into one row
   * under the last tier (`bottom`).
   */
  others: "near" | "bottom";
  /** With `near`: functions that go above their neighbour, not below. */
  above: string[];
}

export const TEMPLATES: Template[] = [
  {
    id: "three-tier",
    category: "campus",
    name: "Three-tier",
    description: "Core, distribution and access, from top to bottom.",
    tiers: [
      { label: "Core", functions: ["Core"] },
      { label: "Distribution", functions: ["Distribution"] },
      { label: "Access", functions: ["Access"] },
    ],
    others: "near",
    above: ["WAN router"],
  },
  {
    id: "spine-leaf",
    category: "datacenter",
    name: "Spine-Leaf",
    description: "Spines over leaves, everything else below its leaf.",
    tiers: [
      { label: "Spine", functions: ["Spine"] },
      { label: "Leaf", functions: ["Leaf", "Border"] },
    ],
    others: "bottom",
    above: [],
  },
];

/** As many devices of one block stand beside each other; more wrap into further lines. */
export const MAX_BLOCK_COLUMNS = 6;
const GAP_X = 60;
const GAP_Y = 180;
const LINE_GAP = 30;
const BAND_PADDING = 40;
const MARGIN = 40;
const LABEL_ROOM = 120;

interface Device {
  id: string;
  name: string;
}

const byName = (a: Device, b: Device) =>
  a.name.localeCompare(b.name, undefined, { numeric: true });

/** The row of every device; rows may be negative (above the first tier). */
function rowsOf(
  template: Template,
  diagram: Diagram,
  functions: Record<string, string>,
): Map<string, number> {
  const functionOf = (name: string) => functions[name] ?? "";
  const rows = new Map<string, number>();
  for (const node of diagram.nodes) {
    const tier = template.tiers.findIndex((t) =>
      t.functions.includes(functionOf(node.name)),
    );
    if (tier >= 0) rows.set(node.id, tier);
  }
  // Outwards from the tiers, one step at a time.
  let placed = [...rows.keys()];
  while (placed.length > 0) {
    const next: string[] = [];
    for (const id of placed) {
      for (const link of diagram.links) {
        if (link.a_id !== id && link.b_id !== id) continue;
        const other = link.a_id === id ? link.b_id : link.a_id;
        if (rows.has(other)) continue;
        const node = diagram.nodes.find((n) => n.id === other)!;
        const step = template.above.includes(functionOf(node.name)) ? -1 : 1;
        rows.set(
          other,
          template.others === "bottom"
            ? template.tiers.length
            : rows.get(id)! + step,
        );
        next.push(other);
      }
    }
    placed = next;
  }
  // What no link leads to stands at the bottom.
  const last = Math.max(template.tiers.length - 1, ...rows.values());
  for (const node of diagram.nodes) {
    if (!rows.has(node.id)) rows.set(node.id, last + 1);
  }
  return rows;
}

interface Block {
  devices: Device[];
  /** Where its middle would like to be: under (or over) the devices it is linked to. */
  center: number;
}

/** The devices of one row, those with the same neighbours in already placed rows together. */
function blocksOf(
  devices: Device[],
  diagram: Diagram,
  centers: Map<string, number>,
): Block[] {
  const groups = new Map<string, { devices: Device[]; linked: string[] }>();
  for (const device of [...devices].sort(byName)) {
    const linked = [
      ...new Set(
        diagram.links.flatMap((link) => {
          if (link.a_id === device.id && centers.has(link.b_id))
            return [link.b_id];
          if (link.b_id === device.id && centers.has(link.a_id))
            return [link.a_id];
          return [];
        }),
      ),
    ].sort();
    const key = linked.join(" ");
    const group = groups.get(key) ?? { devices: [], linked };
    groups.set(key, {
      linked,
      devices: [...group.devices, device],
    });
  }
  return [...groups.values()]
    .map(({ devices: members, linked }) => ({
      devices: members,
      center: linked.length
        ? linked.reduce((sum, id) => sum + centers.get(id)!, 0) / linked.length
        : 0,
    }))
    .sort(
      (a, b) => a.center - b.center || byName(a.devices[0]!, b.devices[0]!),
    );
}

const widthOf = (count: number) =>
  Math.min(count, MAX_BLOCK_COLUMNS) * (NODE_WIDTH + GAP_X) - GAP_X;

/** The left edge of each block: near its wish, never on another, the row balanced as a whole. */
function leftEdges(blocks: Block[]): number[] {
  let end = -Infinity;
  const lefts = blocks.map((block) => {
    const width = widthOf(block.devices.length);
    const left = Math.max(block.center - width / 2, end + GAP_X);
    end = left + width;
    return left;
  });
  const pushed =
    lefts.reduce(
      (sum, left, i) =>
        sum + left + widthOf(blocks[i]!.devices.length) / 2 - blocks[i]!.center,
      0,
    ) / blocks.length;
  return lefts.map((left) => left - pushed);
}

interface Band {
  label: string;
  top: number;
  bottom: number;
}

/** The row labels right of the map and the dashed lines between the rows. */
function rowMarks(bands: Band[], lefts: number[]): Annotation[] {
  const left = Math.min(...lefts) - MARGIN;
  const right = Math.max(...lefts) + NODE_WIDTH + MARGIN;
  const mark = (id: string, kind: AnnotationKind, at: Point): Annotation => ({
    ...newAnnotation(kind, at, id),
    x: at.x,
    y: at.y,
    templated: true,
  });
  const labels = bands.map((band, i) => ({
    ...mark(`template-label-${i}`, "label", {
      x: right,
      y: (band.top + band.bottom) / 2 - 10,
    }),
    text: band.label,
  }));
  const dividers = bands.slice(1).map((band, i) => ({
    ...mark(`template-line-${i}`, "line", {
      x: left,
      y: (bands[i]!.bottom + band.top) / 2 - LINE_THICKNESS / 2,
    }),
    width: right + LABEL_ROOM - left,
    color: "purple" as const,
  }));
  return [...labels, ...dividers];
}

/**
 * Arranges the map by a template. `functions` is by device name; the answer holds the places by
 * node key, and the labels and lines of the rows.
 */
export function applyTemplate(
  template: Template,
  diagram: Diagram,
  functions: Record<string, string>,
): { positions: Positions; layout: AppliedLayout; annotations: Annotation[] } {
  const keys = nodeKeys(diagram);
  const rows = rowsOf(template, diagram, functions);
  const order = [...new Set(rows.values())].sort((a, b) => a - b);
  // The tiers first, from the top, then outwards: each row is placed by the ones before it.
  const first = order.filter((row) => row >= 0);
  const above = order.filter((row) => row < 0).reverse();

  const centers = new Map<string, number>();
  const lefts = new Map<string, number>();
  const lines = new Map<string, number>();
  const heights = new Map<number, number>();
  for (const row of [...first, ...above]) {
    const blocks = blocksOf(
      diagram.nodes.filter((node) => rows.get(node.id) === row),
      diagram,
      centers,
    );
    const edges = leftEdges(blocks);
    blocks.forEach((block, b) => {
      block.devices.forEach((device, i) => {
        const left = edges[b]! + (i % MAX_BLOCK_COLUMNS) * (NODE_WIDTH + GAP_X);
        lefts.set(device.id, left);
        lines.set(device.id, Math.floor(i / MAX_BLOCK_COLUMNS));
        centers.set(device.id, left + NODE_WIDTH / 2);
      });
    });
    const deepest = Math.max(
      ...blocks.map((b) => Math.ceil(b.devices.length / MAX_BLOCK_COLUMNS)),
    );
    heights.set(row, deepest * (NODE_HEIGHT + LINE_GAP) - LINE_GAP);
  }

  const tops = new Map<number, number>();
  let y = 0;
  for (const row of order) {
    tops.set(row, y);
    y += heights.get(row)! + GAP_Y;
  }

  const positions = Object.fromEntries(
    diagram.nodes.map((node) => [
      keys.get(node.id)!,
      {
        x: lefts.get(node.id)!,
        y:
          tops.get(rows.get(node.id)!)! +
          lines.get(node.id)! * (NODE_HEIGHT + LINE_GAP),
      },
    ]),
  );
  const bands = template.tiers.flatMap((tier, row) => {
    const top = tops.get(row);
    return top === undefined
      ? []
      : [
          {
            label: tier.label,
            top: top - BAND_PADDING,
            bottom: top + heights.get(row)! + BAND_PADDING,
          },
        ];
  });
  return {
    positions,
    layout: { template: template.id },
    annotations: rowMarks(bands, [...lefts.values()]),
  };
}
