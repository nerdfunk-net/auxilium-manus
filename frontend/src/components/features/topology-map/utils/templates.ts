/** The layout templates: which function goes into which row, and where each device then sits. */
import type { Annotation } from "../types/annotations";
import { UNKNOWN_FUNCTION } from "../types/device-functions";
import type { AppliedLayout, TemplateId } from "../types/layout";
import type { Diagram, Positions } from "../types/topology-map";
import { arrangeBlocks, byName, type Device } from "./block-layout";
import { NODE_HEIGHT, NODE_WIDTH } from "./geometry";
import { nodeKeys } from "./layout";
import {
  type Band,
  type Group,
  groupMarks,
  rowMarks,
  zoneMarks,
} from "./template-marks";

interface TemplateInfo {
  id: TemplateId;
  categories: ("campus" | "datacenter" | "wan")[];
  name: string;
  description: string;
}

/** Rows of functions from top to bottom. */
export interface TierTemplate extends TemplateInfo {
  arrangement: "tiers";
  /** The named rows, top to bottom; rows next to each other with one label are one zone. */
  tiers: { label: string; functions: string[] }[];
  /**
   * Where a device of another function goes: next to its neighbour (`near`), or into one row
   * under the last tier (`bottom`).
   */
  others: "near" | "bottom";
  /** With `near`: functions that go above their neighbour, not below. */
  above: string[];
  /** With `near`: an unknown neighbour of these goes above them (the provider's side). */
  upstreamOf?: string[];
  /**
   * `lines` names the rows and divides them; `frames` frames each zone, and the devices
   * hanging off each switch of the last tier.
   */
  marks: "lines" | "frames";
  /** The least room between two devices of a tier; links between them carry labels. */
  tierGap?: number;
  /** Devices of `function` linked to one of `linkedTo` stand framed beside that row. */
  side?: { title: string; function: string; linkedTo: string };
}

/** The core in the middle and a block for everything around it (`block-layout.ts`). */
export interface BlockTemplate extends TemplateInfo {
  arrangement: "blocks";
  /** Without a device of this function there is nothing to arrange around. */
  needs: string;
}

export type Template = TierTemplate | BlockTemplate;

export const TEMPLATES: Template[] = [
  {
    id: "three-tier",
    arrangement: "tiers",
    categories: ["campus"],
    name: "Three-tier",
    description: "Core, distribution and access, from top to bottom.",
    tiers: [
      { label: "Core", functions: ["Core"] },
      { label: "Distribution", functions: ["Distribution"] },
      { label: "Access", functions: ["Access"] },
    ],
    others: "near",
    above: ["WAN router"],
    marks: "lines",
  },
  {
    id: "spine-leaf",
    arrangement: "tiers",
    categories: ["datacenter"],
    name: "Spine-Leaf",
    description: "Spines over leaves, everything else below its leaf.",
    tiers: [
      { label: "Spine", functions: ["Spine"] },
      { label: "Leaf", functions: ["Leaf", "Border"] },
    ],
    others: "bottom",
    above: [],
    marks: "lines",
  },
  {
    id: "campus-edge",
    arrangement: "tiers",
    categories: ["campus", "wan"],
    name: "Campus with WAN edge",
    description:
      "WAN routers and firewalls over core, distribution and access, framed by zone, with a DMZ.",
    tiers: [
      { label: "WAN / Edge", functions: ["WAN router"] },
      { label: "WAN / Edge", functions: ["Firewall"] },
      { label: "Core Layer", functions: ["Core"] },
      { label: "Distribution Layer", functions: ["Distribution"] },
      { label: "Access Layer", functions: ["Access"] },
    ],
    others: "near",
    above: [],
    upstreamOf: ["WAN router"],
    marks: "frames",
    tierGap: 180,
    side: { title: "DMZ", function: "Server", linkedTo: "Firewall" },
  },
  {
    id: "ha-campus",
    arrangement: "blocks",
    needs: "Core",
    categories: ["campus"],
    name: "High availability campus",
    description:
      "A layer 3 core in the middle, distribution blocks above, WAN, data center and internet blocks below.",
  },
];

/** As many devices of one block stand beside each other; more wrap into further lines. */
export const MAX_BLOCK_COLUMNS = 6;
const GAP_X = 60;
const GAP_Y = 180;
const LINE_GAP = 30;
const BAND_PADDING = 40;
const SIDE_ROOM = 160;

const neighboursOf = (diagram: Diagram, id: string): string[] =>
  diagram.links.flatMap((link) => {
    if (link.a_id === id) return [link.b_id];
    return link.b_id === id ? [link.a_id] : [];
  });

/**
 * With framed zones, the rows that do not depend on which device is walked first: providers
 * above what they feed, what an access switch has below it, and everything else that hangs
 * off a higher tier beside that tier, as guests of its zone.
 */
function settleOthers(
  template: TierTemplate,
  diagram: Diagram,
  functions: Record<string, string>,
  rows: Map<string, number>,
  aside: Set<string>,
): Map<string, number> {
  const guests = new Map<string, number>();
  if (template.marks !== "frames") return guests;
  const functionOf = new Map(
    diagram.nodes.map((n) => [n.id, functions[n.name] ?? ""]),
  );
  const tiered = [...rows].sort(([, a], [, b]) => a - b);
  const last = template.tiers.length - 1;
  const free = (id: string) => !rows.has(id) && !aside.has(id);
  for (const [id, row] of tiered) {
    if (!template.upstreamOf?.includes(functionOf.get(id)!)) continue;
    for (const other of neighboursOf(diagram, id)) {
      if (
        free(other) &&
        ["", UNKNOWN_FUNCTION].includes(functionOf.get(other)!)
      )
        rows.set(other, row - 1);
    }
  }
  for (const [id, row] of tiered) {
    if (row !== last) continue;
    for (const other of neighboursOf(diagram, id)) {
      if (free(other)) rows.set(other, last + 1);
    }
  }
  // Breadth first from the top tier down: the higher zone wins a shared device.
  const queue = tiered.filter(([, row]) => row < last);
  for (const [id, row] of queue) {
    for (const other of neighboursOf(diagram, id)) {
      if (!free(other) || guests.has(other)) continue;
      guests.set(other, row);
      queue.push([other, row]);
    }
  }
  return guests;
}

/** The row of every device; rows may be negative (above the first tier). */
function rowsOf(
  template: TierTemplate,
  diagram: Diagram,
  functions: Record<string, string>,
  aside: Set<string>,
): { rows: Map<string, number>; guests: Map<string, number> } {
  const functionOf = (name: string) => functions[name] ?? "";
  const rows = new Map<string, number>();
  for (const node of diagram.nodes) {
    const tier = template.tiers.findIndex((t) =>
      t.functions.includes(functionOf(node.name)),
    );
    if (tier >= 0) rows.set(node.id, tier);
  }
  const guests = settleOthers(template, diagram, functions, rows, aside);
  // Outwards from the tiers, one step at a time.
  let placed = [...rows.keys()];
  while (placed.length > 0) {
    const next: string[] = [];
    for (const id of placed) {
      for (const link of diagram.links) {
        if (link.a_id !== id && link.b_id !== id) continue;
        const other = link.a_id === id ? link.b_id : link.a_id;
        if (rows.has(other) || aside.has(other) || guests.has(other)) continue;
        const node = diagram.nodes.find((n) => n.id === other)!;
        // Behind a provider is further from the network still.
        const upstream = template.upstreamOf && rows.get(id)! < 0;
        const step =
          upstream || template.above.includes(functionOf(node.name)) ? -1 : 1;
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
    if (!rows.has(node.id) && !aside.has(node.id) && !guests.has(node.id))
      rows.set(node.id, last + 1);
  }
  return { rows, guests };
}

/** The devices that stand beside the row of `side.linkedTo`, and that row. */
function asideOf(
  { side, tiers }: TierTemplate,
  diagram: Diagram,
  functions: Record<string, string>,
): { devices: Device[]; row: number } {
  const row = tiers.findIndex((t) =>
    t.functions.includes(side?.linkedTo ?? ""),
  );
  if (!side || row < 0) return { devices: [], row };
  const anchors = new Set(
    diagram.nodes
      .filter((n) => functions[n.name] === side.linkedTo)
      .map((n) => n.id),
  );
  const devices = diagram.nodes
    .filter(
      (node) =>
        functions[node.name] === side.function &&
        diagram.links.some(
          (l) =>
            (l.a_id === node.id && anchors.has(l.b_id)) ||
            (l.b_id === node.id && anchors.has(l.a_id)),
        ),
    )
    .sort(byName);
  return { devices, row };
}

interface Block {
  /** The devices of placed rows these are linked to. */
  linked: string[];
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
      linked,
      devices: members,
      center: linked.length
        ? linked.reduce((sum, id) => sum + centers.get(id)!, 0) / linked.length
        : 0,
    }))
    .sort(
      (a, b) => a.center - b.center || byName(a.devices[0]!, b.devices[0]!),
    );
}

const widthOf = (count: number, gap: number) =>
  Math.min(count, MAX_BLOCK_COLUMNS) * (NODE_WIDTH + gap) - gap;

/** The left edge of each block: near its wish, never on another, the row balanced as a whole. */
function leftEdges(blocks: Block[], gap: number): number[] {
  let end = -Infinity;
  const lefts = blocks.map((block) => {
    const width = widthOf(block.devices.length, gap);
    const left = Math.max(block.center - width / 2, end + gap);
    end = left + width;
    return left;
  });
  const pushed =
    lefts.reduce(
      (sum, left, i) =>
        sum +
        left +
        widthOf(blocks[i]!.devices.length, gap) / 2 -
        blocks[i]!.center,
      0,
    ) / blocks.length;
  return lefts.map((left) => left - pushed);
}

interface Places {
  rows: Map<string, number>;
  lefts: Map<string, number>;
  lines: Map<string, number>;
  heights: Map<number, number>;
}

/**
 * Puts devices to the right of their row, in one column per row so that no link to one of
 * them runs behind another. Fills `places`.
 */
function placeBeside(
  devices: [Device, number][],
  { rows, lefts, lines, heights }: Places,
) {
  for (const row of new Set(devices.map(([, row]) => row))) {
    // Right of that row and the ones above it; what is further down may be wider.
    const beside = [...lefts].filter(([id]) => rows.get(id)! <= row);
    const start =
      Math.max(...beside.map(([, left]) => left)) + NODE_WIDTH + SIDE_ROOM;
    const here = devices.filter(([, at]) => at === row);
    here.forEach(([device], i) => {
      lefts.set(device.id, start);
      lines.set(device.id, i);
      rows.set(device.id, row);
    });
    heights.set(
      row,
      Math.max(
        heights.get(row)!,
        here.length * (NODE_HEIGHT + LINE_GAP) - LINE_GAP,
      ),
    );
  }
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
  if (template.arrangement === "blocks") {
    return {
      ...arrangeBlocks(diagram, functions),
      layout: { template: template.id },
    };
  }
  const keys = nodeKeys(diagram);
  const aside = asideOf(template, diagram, functions);
  const { rows, guests } = rowsOf(
    template,
    diagram,
    functions,
    new Set(aside.devices.map((d) => d.id)),
  );
  const order = [...new Set(rows.values())].sort((a, b) => a - b);
  // The tiers first, from the top, then outwards: each row is placed by the ones before it.
  const first = order.filter((row) => row >= 0);
  const above = order.filter((row) => row < 0).reverse();

  const centers = new Map<string, number>();
  const lefts = new Map<string, number>();
  const lines = new Map<string, number>();
  const heights = new Map<number, number>();
  // The blocks hanging off the last tier, each to be framed.
  const hanging: Device[][] = [];
  for (const row of [...first, ...above]) {
    const blocks = blocksOf(
      diagram.nodes.filter((node) => rows.get(node.id) === row),
      diagram,
      centers,
    );
    const inTier = row >= 0 && row < template.tiers.length;
    const gap = inTier ? (template.tierGap ?? GAP_X) : GAP_X;
    const edges = leftEdges(blocks, gap);
    if (template.marks === "frames" && row === template.tiers.length) {
      const lastTier = template.tiers.length - 1;
      hanging.push(
        ...blocks
          .filter((b) => b.linked.some((id) => rows.get(id) === lastTier))
          .map((b) => b.devices),
      );
    }
    blocks.forEach((block, b) => {
      block.devices.forEach((device, i) => {
        const left = edges[b]! + (i % MAX_BLOCK_COLUMNS) * (NODE_WIDTH + gap);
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

  placeBeside(
    [
      ...aside.devices.map((d): [Device, number] => [d, aside.row]),
      ...diagram.nodes
        .filter((n) => guests.has(n.id))
        .sort(byName)
        .map((n): [Device, number] => [n, guests.get(n.id)!]),
    ],
    { rows, lefts, lines, heights },
  );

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
  const boxOf = (devices: Device[], title: string): Group => {
    const places = devices.map((d) => positions[keys.get(d.id)!]!);
    return {
      title,
      left: Math.min(...places.map((p) => p.x)),
      right: Math.max(...places.map((p) => p.x)) + NODE_WIDTH,
      top: Math.min(...places.map((p) => p.y)),
      bottom: Math.max(...places.map((p) => p.y)) + NODE_HEIGHT,
    };
  };
  const groups = [
    ...(aside.devices.length > 0
      ? [boxOf(aside.devices, template.side!.title)]
      : []),
    ...hanging.map((devices) => boxOf(devices, "")),
  ];

  const bands = template.tiers.reduce<Band[]>((found, tier, row) => {
    const top = tops.get(row);
    if (top === undefined) return found;
    // The last zone also holds what is framed under it.
    const under = row === template.tiers.length - 1 && hanging.length > 0;
    const end = under
      ? tops.get(row + 1)! + heights.get(row + 1)!
      : top + heights.get(row)!;
    const band = {
      label: tier.label,
      top: top - BAND_PADDING,
      bottom: end + BAND_PADDING,
    };
    const above = found.at(-1);
    return above?.label === tier.label
      ? [...found.slice(0, -1), { ...above, bottom: band.bottom }]
      : [...found, band];
  }, []);
  const across = [...lefts.values()];
  return {
    positions,
    layout: { template: template.id },
    annotations:
      template.marks === "frames"
        ? [...zoneMarks(bands, across), ...groupMarks(groups)]
        : rowMarks(bands, across),
  };
}
