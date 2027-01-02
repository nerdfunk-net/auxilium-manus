/**
 * The high availability campus: the core in the middle, the distribution blocks above it and
 * the service blocks (WAN, data center, internet) below. A block is what stays connected once
 * the core is taken away.
 */
import type { Annotation } from "../types/annotations";
import type { Diagram, Positions } from "../types/topology-map";
import { NODE_HEIGHT, NODE_WIDTH } from "./geometry";
import { nodeKeys } from "./layout";
import { type Group, groupMarks, mark } from "./template-marks";

export interface Device {
  id: string;
  name: string;
}

export const byName = (a: Device, b: Device) =>
  a.name.localeCompare(b.name, undefined, { numeric: true });

/** As many devices of one level of a block stand beside each other. */
export const BLOCK_COLUMNS = 4;
const GAP_X = 40;
const BLOCK_GAP = 100;
const CORE_GAP_X = 180;
const CORE_GAP_Y = 260;
const LEVEL_GAP = 130;
const LINE_GAP = 30;
const CORE_LABEL_ROOM = 180;

/** Below the core, left to right; the first whose functions a block has is its name. */
const SERVICES = [
  { title: "WAN", functions: ["WAN router"] },
  { title: "Internet", functions: ["Firewall"] },
  { title: "Data Center", functions: ["Server", "Leaf"] },
];
const SERVICE_ORDER = ["WAN", "Data Center", "Internet"];
const USERS = "Distribution Block";

interface Block {
  title: string;
  /** From the core outwards. */
  levels: Device[][];
}

const neighbours = (diagram: Diagram, id: string): string[] =>
  diagram.links.flatMap((link) => {
    if (link.a_id === id) return [link.b_id];
    return link.b_id === id ? [link.a_id] : [];
  });

/** The ids reachable from `start` without passing the core. */
function componentOf(
  diagram: Diagram,
  start: string,
  core: Set<string>,
): Set<string> {
  const found = new Set([start]);
  // A set grows while it is walked, so this reaches everything.
  for (const id of found) {
    for (const other of neighbours(diagram, id)) {
      if (!core.has(other)) found.add(other);
    }
  }
  return found;
}

/**
 * What is cabled to the core first, then one step further at a time. Of those the
 * distribution switches, with their peers, if there are any.
 */
function levelsOf(
  members: Device[],
  diagram: Diagram,
  core: Set<string>,
  functions: Record<string, string>,
): Device[][] {
  const distribution = members.filter(
    (d) => functions[d.name] === "Distribution",
  );
  const uplinked = members.filter((d) =>
    neighbours(diagram, d.id).some((id) => core.has(id)),
  );
  const uplinks = uplinked.filter((d) => distribution.includes(d));
  // A peer stands beside its pair, also without a link of its own to the core.
  const pairs = distribution.filter(
    (d) =>
      uplinks.includes(d) ||
      neighbours(diagram, d.id).some((id) => uplinks.some((u) => u.id === id)),
  );
  const first = [pairs, uplinked, distribution, members].find(
    (set) => set.length,
  )!;
  const levels = [first];
  const placed = new Set(first.map((d) => d.id));
  while (placed.size < members.length) {
    const reached = new Set(
      levels.at(-1)!.flatMap((d) => neighbours(diagram, d.id)),
    );
    const next = members.filter((d) => reached.has(d.id) && !placed.has(d.id));
    if (next.length === 0) break;
    next.forEach((d) => placed.add(d.id));
    levels.push(next);
  }
  return levels;
}

/** The blocks of the map, and the devices that nothing connects to the core. */
function blocksOf(
  diagram: Diagram,
  core: Set<string>,
  functions: Record<string, string>,
): { blocks: Block[]; strays: Device[] } {
  const seen = new Set(core);
  const blocks: Block[] = [];
  const strays: Device[] = [];
  for (const node of [...diagram.nodes].sort(byName)) {
    if (seen.has(node.id)) continue;
    const ids = componentOf(diagram, node.id, core);
    ids.forEach((id) => seen.add(id));
    const members = diagram.nodes.filter((n) => ids.has(n.id)).sort(byName);
    const linked = members.some((d) =>
      neighbours(diagram, d.id).some((id) => core.has(id)),
    );
    if (core.size > 0 && !linked) {
      strays.push(...members);
      continue;
    }
    const service = SERVICES.find((s) =>
      members.some((d) => s.functions.includes(functions[d.name] ?? "")),
    );
    blocks.push({
      title: service?.title ?? USERS,
      levels: levelsOf(members, diagram, core, functions),
    });
  }
  return { blocks, strays };
}

const span = (count: number, gap: number) => count * (NODE_WIDTH + gap) - gap;

const widthOf = (block: Block) =>
  span(
    Math.max(
      ...block.levels.map((level) => Math.min(level.length, BLOCK_COLUMNS)),
    ),
    GAP_X,
  );

const linesOf = (count: number) => Math.ceil(count / BLOCK_COLUMNS);

/**
 * Places one row of blocks, centred on zero. `side` is -1 above the core and 1 below it,
 * `edge` the side of the core row the blocks grow away from.
 */
function placeRow(
  blocks: Block[],
  side: -1 | 1,
  edge: number,
  places: Positions,
) {
  const total =
    blocks.reduce((sum, block) => sum + widthOf(block) + BLOCK_GAP, 0) -
    BLOCK_GAP;
  // Every level starts at the same distance in all blocks of the row.
  const starts = [CORE_GAP_Y];
  const deepest = Math.max(0, ...blocks.map((b) => b.levels.length));
  for (let level = 1; level < deepest; level++) {
    const lines = Math.max(
      ...blocks.map((b) => linesOf(b.levels[level - 1]?.length ?? 0)),
    );
    starts.push(
      starts[level - 1]! +
        lines * (NODE_HEIGHT + LINE_GAP) -
        LINE_GAP +
        LEVEL_GAP,
    );
  }
  let left = -total / 2;
  for (const block of blocks) {
    const width = widthOf(block);
    block.levels.forEach((level, l) => {
      level.forEach((device, i) => {
        const line = Math.floor(i / BLOCK_COLUMNS);
        const inLine = Math.min(
          level.length - line * BLOCK_COLUMNS,
          BLOCK_COLUMNS,
        );
        const away = starts[l]! + line * (NODE_HEIGHT + LINE_GAP);
        places[device.id] = {
          x:
            left +
            (width - span(inLine, GAP_X)) / 2 +
            (i % BLOCK_COLUMNS) * (NODE_WIDTH + GAP_X),
          y: side < 0 ? edge - away - NODE_HEIGHT : edge + away,
        };
      });
    });
    left += width + BLOCK_GAP;
  }
}

export function arrangeBlocks(
  diagram: Diagram,
  functions: Record<string, string>,
): { positions: Positions; annotations: Annotation[] } {
  const cores = diagram.nodes
    .filter((node) => functions[node.name] === "Core")
    .sort(byName);
  const core = new Set(cores.map((d) => d.id));
  const { blocks, strays } = blocksOf(diagram, core, functions);

  // By node id first; the core row is at zero, centred.
  const places: Positions = {};
  const coreLeft = -span(cores.length, CORE_GAP_X) / 2;
  cores.forEach((device, i) => {
    places[device.id] = {
      x: coreLeft + i * (NODE_WIDTH + CORE_GAP_X),
      y: 0,
    };
  });
  const above = blocks.filter((b) => b.title === USERS);
  const below = SERVICE_ORDER.flatMap((title) =>
    blocks.filter((b) => b.title === title),
  );
  placeRow(above, -1, 0, places);
  placeRow(below, 1, NODE_HEIGHT, places);
  const bottom = Math.max(
    NODE_HEIGHT,
    ...Object.values(places).map((p) => p.y + NODE_HEIGHT),
  );
  strays.forEach((device, i) => {
    places[device.id] = {
      x: i * (NODE_WIDTH + GAP_X) - span(strays.length, GAP_X) / 2,
      y: bottom + LEVEL_GAP,
    };
  });

  // The map starts at the top, as the other layouts do.
  const top = Math.min(...Object.values(places).map((p) => p.y));
  const keys = nodeKeys(diagram);
  const positions = Object.fromEntries(
    diagram.nodes.map((node) => {
      const { x, y } = places[node.id]!;
      return [keys.get(node.id)!, { x, y: y - top }];
    }),
  );
  const frames: Group[] = [...above, ...below].map((block) => {
    const at = block.levels.flat().map((d) => positions[keys.get(d.id)!]!);
    return {
      title: block.title,
      left: Math.min(...at.map((p) => p.x)),
      right: Math.max(...at.map((p) => p.x)) + NODE_WIDTH,
      top: Math.min(...at.map((p) => p.y)),
      bottom: Math.max(...at.map((p) => p.y)) + NODE_HEIGHT,
    };
  });
  const coreLabel =
    cores.length > 0
      ? [
          {
            ...mark("template-core", "label", {
              x: coreLeft - CORE_LABEL_ROOM,
              y: NODE_HEIGHT / 2 - 10 - top,
            }),
            text: "Layer 3 Core",
          },
        ]
      : [];
  return { positions, annotations: [...groupMarks(frames), ...coreLabel] };
}
