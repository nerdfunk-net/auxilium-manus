import {
  FOREGROUND_Z_INDEX,
  type CanvasGroup,
  type HandleSide,
  type PersistedCanvasNode,
  type Waypoint,
  type WorkflowCanvasEdge,
} from "../types/workflow-canvas";
import { groupNodeId } from "./canvas-group-projection";

/** The canvas arrays a layout is read from and written back to. */
export interface LayoutArrays {
  nodes: PersistedCanvasNode[];
  edges: WorkflowCanvasEdge[];
  groups: CanvasGroup[];
}

interface Placement {
  position: { x: number; y: number };
  parentId?: string;
  incomeHandleSide?: HandleSide;
  outcomeHandleSide?: HandleSide;
}

interface NodePlacement extends Placement {
  /** Only for user-resizable decorations. */
  size?: { width: number; height: number };
}

/** Where some items sat, and nothing else: applying it never reverts other edits. */
export interface LayoutSnapshot {
  nodes: Map<string, NodePlacement>;
  groups: Map<string, Placement>;
  waypoints: Map<string, Waypoint[] | undefined>;
}

const RESIZABLE_NODE_TYPES = new Set(["labelNode", "noteNode", "backgroundNode"]);
/** Node types whose z-index follows whether they sit on a background. */
const PARENT_LAYERED_NODE_TYPES = new Set(["labelNode", "noteNode", "workflowNode"]);

function resizableSize(node: PersistedCanvasNode): NodePlacement["size"] {
  if (!RESIZABLE_NODE_TYPES.has(node.type ?? "")) return undefined;
  const width = node.width ?? node.measured?.width;
  const height = node.height ?? node.measured?.height;
  return width && height ? { width, height } : undefined;
}

/** `ids`: node, group (or group node) and edge ids of the items about to change. */
export function captureLayout(
  { nodes, edges, groups }: LayoutArrays,
  ids: ReadonlySet<string>,
): LayoutSnapshot {
  return {
    nodes: new Map(
      nodes.filter((n) => ids.has(n.id)).map((n) => [
        n.id,
        {
          position: n.position,
          parentId: n.parentId,
          incomeHandleSide: n.data.incomeHandleSide,
          outcomeHandleSide: n.data.outcomeHandleSide,
          size: resizableSize(n),
        },
      ]),
    ),
    groups: new Map(
      groups.filter((g) => ids.has(g.id) || ids.has(groupNodeId(g.id))).map((g) => [
        g.id,
        {
          position: g.position,
          parentId: g.parentId,
          incomeHandleSide: g.incomeHandleSide,
          outcomeHandleSide: g.outcomeHandleSide,
        },
      ]),
    ),
    waypoints: new Map(
      edges.filter((e) => ids.has(e.id)).map((e) => [e.id, e.data?.waypoints]),
    ),
  };
}

function samePlace(
  a: { position: Placement["position"]; parentId?: string },
  b: Placement,
): boolean {
  return a.position.x === b.position.x && a.position.y === b.position.y && a.parentId === b.parentId;
}

/** Keeps the array identity when no item changed, which is how "nothing to undo" is detected. */
function mapChanged<T>(items: T[], restore: (item: T) => T): T[] {
  const next = items.map(restore);
  return next.some((item, index) => item !== items[index]) ? next : items;
}

function restoreNode(
  node: PersistedCanvasNode,
  saved: NodePlacement,
  nodeIds: Set<string>,
): PersistedCanvasNode {
  // A position is relative to its background; without that background it means nothing.
  const canPlace = !saved.parentId || nodeIds.has(saved.parentId);
  const moved = canPlace && !samePlace(node, saved);
  const resized =
    saved.size !== undefined &&
    (saved.size.width !== node.width || saved.size.height !== node.height);
  const flipped =
    saved.incomeHandleSide !== node.data.incomeHandleSide ||
    saved.outcomeHandleSide !== node.data.outcomeHandleSide;
  if (!moved && !resized && !flipped) return node;

  let next: PersistedCanvasNode = node;
  if (moved) {
    next = { ...next, position: saved.position, parentId: saved.parentId };
    if (PARENT_LAYERED_NODE_TYPES.has(node.type ?? "")) {
      next = { ...next, zIndex: saved.parentId ? undefined : FOREGROUND_Z_INDEX };
    }
  }
  if (resized && saved.size) {
    next = {
      ...next,
      ...saved.size,
      data: { ...next.data, pluginConfig: { ...next.data.pluginConfig, ...saved.size } },
      // The config panel also writes the size into `style`; keep both in step.
      ...(next.style ? { style: { ...next.style, ...saved.size } } : {}),
    };
  }
  if (flipped) {
    next = {
      ...next,
      data: {
        ...next.data,
        incomeHandleSide: saved.incomeHandleSide,
        outcomeHandleSide: saved.outcomeHandleSide,
      },
    };
  }
  return next;
}

function restoreGroup(group: CanvasGroup, saved: Placement, nodeIds: Set<string>): CanvasGroup {
  const canPlace = !saved.parentId || nodeIds.has(saved.parentId);
  const moved = canPlace && !samePlace(group, saved);
  const flipped =
    saved.incomeHandleSide !== group.incomeHandleSide ||
    saved.outcomeHandleSide !== group.outcomeHandleSide;
  if (!moved && !flipped) return group;
  return {
    ...group,
    ...(moved ? { position: saved.position, parentId: saved.parentId } : {}),
    incomeHandleSide: saved.incomeHandleSide,
    outcomeHandleSide: saved.outcomeHandleSide,
  };
}

function sameWaypoints(a: Waypoint[] | undefined, b: Waypoint[] | undefined): boolean {
  const left = a ?? [];
  const right = b ?? [];
  return (
    left.length === right.length &&
    left.every((point, i) => point.x === right[i].x && point.y === right[i].y)
  );
}

/** Items added since the capture are left alone; items deleted since are ignored. */
export function applyLayout(snapshot: LayoutSnapshot, arrays: LayoutArrays): LayoutArrays {
  const nodeIds = new Set(arrays.nodes.map((n) => n.id));
  return {
    nodes: mapChanged(arrays.nodes, (node) => {
      const saved = snapshot.nodes.get(node.id);
      return saved ? restoreNode(node, saved, nodeIds) : node;
    }),
    groups: mapChanged(arrays.groups, (group) => {
      const saved = snapshot.groups.get(group.id);
      return saved ? restoreGroup(group, saved, nodeIds) : group;
    }),
    edges: mapChanged(arrays.edges, (edge) => {
      if (!snapshot.waypoints.has(edge.id)) return edge;
      const waypoints = snapshot.waypoints.get(edge.id);
      return sameWaypoints(edge.data?.waypoints, waypoints)
        ? edge
        : { ...edge, data: { ...edge.data, waypoints } };
    }),
  };
}

export function snapshotIds({ nodes, groups, waypoints }: LayoutSnapshot): Set<string> {
  return new Set([...nodes.keys(), ...groups.keys(), ...waypoints.keys()]);
}

/** The snapshot without these nodes, or null when nothing is left of it. */
export function withoutNodes(
  snapshot: LayoutSnapshot,
  nodeIds: readonly string[],
): LayoutSnapshot | null {
  const nodes = new Map(snapshot.nodes);
  nodeIds.forEach((id) => nodes.delete(id));
  const next = { ...snapshot, nodes };
  return snapshotIds(next).size > 0 ? next : null;
}
