import type { ElkNode } from "elkjs/lib/elk-api";

import type { Diagram, Positions } from "../types/topology-map";
import { NODE_HEIGHT, NODE_WIDTH } from "./geometry";

const STEP = NODE_HEIGHT + 30;

/** A stable key of each node, by id: its name, so a device keeps its place between answers. */
export function nodeKeys(diagram: Diagram): Map<string, string> {
  const used = new Set<string>();
  return new Map(
    diagram.nodes.map((node) => {
      const name = node.name.toLowerCase();
      const key = used.has(name) ? `${name} ${node.id}` : name;
      used.add(key);
      return [node.id, key];
    }),
  );
}

/** The gap between two columns (or rows) of devices: room for a label near each end. */
const LAYER_GAP = "180";

/** The arrangement ELK proposes for the whole map. Link styles do not change it. */
export async function arrange(
  diagram: Diagram,
  direction: "LR" | "TD",
): Promise<Positions> {
  const keys = nodeKeys(diagram);
  const graph: ElkNode = {
    id: "__root__",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": direction === "LR" ? "RIGHT" : "DOWN",
      // Room between the layers for the port names of the links.
      "elk.layered.spacing.nodeNodeBetweenLayers": LAYER_GAP,
      "elk.spacing.nodeNode": "40",
      "elk.spacing.componentComponent": "60",
    },
    children: diagram.nodes.map((node) => ({
      id: node.id,
      width: NODE_WIDTH,
      height: NODE_HEIGHT,
    })),
    edges: diagram.links.map((link, index) => ({
      id: `e${index}`,
      sources: [link.a_id],
      targets: [link.b_id],
    })),
  };
  // Loaded on first use: the library is large.
  const ELK = (await import("elkjs/lib/elk.bundled.js")).default;
  const result = await new ELK().layout(graph);
  return Object.fromEntries(
    (result.children ?? []).map((child) => [
      keys.get(child.id) ?? child.id,
      { x: child.x ?? 0, y: child.y ?? 0 },
    ]),
  );
}

const overlaps = (positions: Positions, x: number, y: number) =>
  Object.values(positions).some(
    (p) => Math.abs(p.x - x) < NODE_WIDTH && Math.abs(p.y - y) < NODE_HEIGHT,
  );

/**
 * The places of a map the user has arranged: every device stays where it is, and a new one is
 * put beside a neighbour that has a place, in the first free spot downwards.
 */
export function keepPlaces(
  kept: Positions,
  diagram: Diagram,
  proposed: Positions,
): Positions {
  const keys = nodeKeys(diagram);
  const placed: Positions = { ...kept };
  for (const node of diagram.nodes) {
    const key = keys.get(node.id)!;
    if (placed[key]) continue;
    const link = diagram.links.find(
      (l) =>
        (l.a_id === node.id && placed[keys.get(l.b_id)!]) ||
        (l.b_id === node.id && placed[keys.get(l.a_id)!]),
    );
    const beside = link
      ? placed[keys.get(link.a_id === node.id ? link.b_id : link.a_id)!]
      : undefined;
    const x = beside ? beside.x + NODE_WIDTH + 120 : (proposed[key]?.x ?? 0);
    let y = beside ? beside.y : (proposed[key]?.y ?? 0);
    while (overlaps(placed, x, y)) y += STEP;
    placed[key] = { x, y };
  }
  return placed;
}
