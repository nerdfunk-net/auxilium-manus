import type { ElkExtendedEdge, ElkNode, ElkPort, LayoutOptions } from "elkjs/lib/elk-api";

import {
  isCanvasDecorationKind,
  type HandleSide,
  type ProjectedCanvasNode,
  type WorkflowCanvasEdge,
} from "../types/workflow-canvas";
import { nodeHeight, nodeWidth, parentOffset } from "./canvas-coordinates";
import { placeSnake } from "./snake-layout";

export type AutoLayoutStrategy = "top-down" | "bottom-up" | "snake" | "auto";

type ElkStrategy = Exclude<AutoLayoutStrategy, "snake">;

export interface HandleSides {
  income: HandleSide;
  outcome: HandleSide;
}

/** Circular funnel node footprint (`size-10` = 40px), used only as a fallback
 * for a funnel that hasn't been measured by React Flow yet — the shared
 * `nodeWidth`/`nodeHeight` fallback is tuned for workflowNode and would be
 * badly wrong for a 40x40 node. */
const FUNNEL_NODE_SIZE = 40;

const ELK_STRATEGIES: Record<ElkStrategy, { direction: string; sides: HandleSides }> = {
  "top-down": { direction: "DOWN", sides: { income: "top", outcome: "bottom" } },
  "bottom-up": { direction: "UP", sides: { income: "bottom", outcome: "top" } },
  auto: { direction: "RIGHT", sides: { income: "left", outcome: "right" } },
};

const HANDLE_SIDE_TO_ELK: Record<HandleSide, string> = {
  left: "WEST",
  right: "EAST",
  top: "NORTH",
  bottom: "SOUTH",
};

const ROOT_LAYOUT_OPTIONS: LayoutOptions = {
  "elk.algorithm": "layered",
  "elk.layered.spacing.nodeNodeBetweenLayers": "72",
  "elk.spacing.nodeNode": "48",
  "elk.spacing.componentComponent": "80",
};

function portId(nodeId: string, handleId: string): string {
  return `${nodeId}__${handleId}`;
}

/** An edge can name a handle its step no longer has; it then attaches to the step itself. */
function resolvePortReference(
  nodeId: string,
  handleId: string | null | undefined,
  portIds: Set<string>,
): string {
  return handleId && portIds.has(portId(nodeId, handleId)) ? portId(nodeId, handleId) : nodeId;
}

interface PortSpec {
  handleId: string;
  side: string;
}

/**
 * Port assignment is keyed on node *kind* (`node.type`), never on which
 * `data` fields happen to be present — `FunnelCanvasNode` reuses
 * `WorkflowNodeData` and can carry a stale `outcomes`/`requires` array left
 * over from before it became a funnel, so branching on `data.outcomes` would
 * give a funnel spurious multi-outcome ports.
 *
 * The sides are those the layout is about to give the node, not its current ones.
 */
function resolvePorts(
  node: ProjectedCanvasNode,
  sides: HandleSides,
): { target: PortSpec | null; sources: PortSpec[] } {
  const incomeSide = HANDLE_SIDE_TO_ELK[sides.income];
  const outcomeSide = HANDLE_SIDE_TO_ELK[sides.outcome];

  if (node.type === "funnelNode") {
    return {
      target: { handleId: "input", side: incomeSide },
      sources: [{ handleId: "output", side: outcomeSide }],
    };
  }

  if (node.type === "groupNode") {
    const hasTarget =
      (node.data.requires?.length ?? 0) > 0 || (node.data.requiresParsed?.length ?? 0) > 0;
    return {
      target: hasTarget ? { handleId: "input", side: incomeSide } : null,
      sources: [{ handleId: "success", side: outcomeSide }],
    };
  }

  // workflowNode (and any other non-decoration, non-funnel, non-group kind).
  const hasTarget = (node.data.requires?.length ?? 0) > 0;
  const outcomes = node.data.outcomes ?? [];
  return {
    target: hasTarget ? { handleId: "input", side: incomeSide } : null,
    sources: outcomes.map((outcome) => ({ handleId: outcome.name, side: outcomeSide })),
  };
}

function resolveNodeSize(node: ProjectedCanvasNode): { width: number; height: number } {
  if (node.type === "funnelNode") {
    return {
      width: node.measured?.width ?? node.width ?? FUNNEL_NODE_SIZE,
      height: node.measured?.height ?? node.height ?? FUNNEL_NODE_SIZE,
    };
  }
  return { width: nodeWidth(node), height: nodeHeight(node) };
}

function buildElkPorts(node: ProjectedCanvasNode, sides: HandleSides): ElkPort[] {
  const { target, sources } = resolvePorts(node, sides);
  const specs = target ? [target, ...sources] : sources;
  return specs.map((spec, index) => ({
    id: portId(node.id, spec.handleId),
    layoutOptions: {
      "elk.port.side": spec.side,
      "elk.port.index": String(index),
    },
  }));
}

function buildElkNode(
  node: ProjectedCanvasNode,
  sides: HandleSides,
  fixedPosition?: { x: number; y: number },
): ElkNode {
  const size = resolveNodeSize(node);
  // Outcome dots sit off-centre on a top or bottom side, and ELK would line the
  // next step up with the dot: a chain would drift sideways like a staircase.
  const vertical = sides.outcome === "top" || sides.outcome === "bottom";
  const ports = vertical ? [] : buildElkPorts(node, sides);
  return {
    id: node.id,
    width: size.width,
    height: size.height,
    ports,
    ...(ports.length > 1 ? { layoutOptions: { "elk.portConstraints": "FIXED_ORDER" } } : {}),
    ...(fixedPosition ? { x: fixedPosition.x, y: fixedPosition.y } : {}),
  };
}

function absolutePosition(
  node: ProjectedCanvasNode,
  nodesById: Map<string, ProjectedCanvasNode>,
): { x: number; y: number } {
  const offset = parentOffset(node, nodesById);
  return { x: node.position.x + offset.x, y: node.position.y + offset.y };
}

export interface BuildElkGraphOptions {
  strategy: ElkStrategy;
  /**
   * `null` lays out every non-decoration node passed in. A non-null array
   * scopes the layout to just those node ids — any *other* node with an edge
   * into/out of the selection is included in the graph as a pinned anchor
   * purely to influence ranking; its own position is excluded from
   * `movableNodeIds` and is never written back by `applyPositions`.
   */
  selectedNodeIds: string[] | null;
}

export interface BuiltElkGraph {
  graph: ElkNode;
  /** Node ids ELK is free to move — excludes pinned selection-boundary anchors. */
  movableNodeIds: Set<string>;
}

/** The nodes a layout moves, and the unselected neighbours that anchor them. */
function partitionNodes(
  nodes: ProjectedCanvasNode[],
  edges: WorkflowCanvasEdge[],
  selectedNodeIds: string[] | null,
) {
  const layoutable = nodes.filter((node) => !isCanvasDecorationKind(node.data.kind));
  const nodesById = new Map(nodes.map((node) => [node.id, node]));

  const selectedIds = selectedNodeIds ? new Set(selectedNodeIds) : null;
  const movable = selectedIds ? layoutable.filter((node) => selectedIds.has(node.id)) : layoutable;
  const movableNodeIds = new Set(movable.map((node) => node.id));

  const pinned: ProjectedCanvasNode[] = [];
  if (selectedIds) {
    const pinnedIds = new Set<string>();
    for (const edge of edges) {
      const sourceMovable = movableNodeIds.has(edge.source);
      const targetMovable = movableNodeIds.has(edge.target);
      if (sourceMovable === targetMovable) continue; // both inside or both outside the selection
      const externalId = sourceMovable ? edge.target : edge.source;
      if (pinnedIds.has(externalId) || movableNodeIds.has(externalId)) continue;
      const externalNode = nodesById.get(externalId);
      if (!externalNode || isCanvasDecorationKind(externalNode.data.kind)) continue;
      pinnedIds.add(externalId);
      pinned.push(externalNode);
    }
  }

  return { movable, movableNodeIds, pinned, nodesById };
}

export function buildElkGraph(
  nodes: ProjectedCanvasNode[],
  edges: WorkflowCanvasEdge[],
  options: BuildElkGraphOptions,
): BuiltElkGraph {
  const { movable, movableNodeIds, pinned, nodesById } = partitionNodes(
    nodes,
    edges,
    options.selectedNodeIds,
  );
  const { direction, sides } = ELK_STRATEGIES[options.strategy];

  const graphNodeIds = new Set<string>([...movableNodeIds, ...pinned.map((node) => node.id)]);

  const elkNodes: ElkNode[] = [
    ...movable.map((node) => buildElkNode(node, sides)),
    ...pinned.map((node) =>
      buildElkNode(node, sides, absolutePosition(node, nodesById)),
    ),
  ];

  const portIds = new Set(elkNodes.flatMap((node) => node.ports?.map((p) => p.id) ?? []));
  const elkEdges: ElkExtendedEdge[] = edges
    .filter((edge) => graphNodeIds.has(edge.source) && graphNodeIds.has(edge.target))
    .filter((edge) => movableNodeIds.has(edge.source) || movableNodeIds.has(edge.target))
    .map((edge) => ({
      id: edge.id,
      sources: [resolvePortReference(edge.source, edge.sourceHandle, portIds)],
      targets: [resolvePortReference(edge.target, edge.targetHandle, portIds)],
    }));

  const layoutOptions: LayoutOptions = {
    ...ROOT_LAYOUT_OPTIONS,
    "elk.direction": direction,
  };
  if (pinned.length > 0) {
    // ELK's layered algorithm has no hard "pin node in place" primitive.
    // Interactive mode biases crossing minimization toward each node's given
    // x/y instead of guaranteeing them — the closest available approximation.
    layoutOptions["elk.interactiveLayout"] = "true";
    layoutOptions["elk.layered.crossingMinimization.strategy"] = "INTERACTIVE";
  }

  return {
    graph: {
      id: "__root__",
      layoutOptions,
      children: elkNodes,
      edges: elkEdges,
    },
    movableNodeIds,
  };
}

/** Writes absolute positions back, converting to parent-relative where needed. */
export function applyPositions(
  nodes: ProjectedCanvasNode[],
  positionById: Map<string, { x: number; y: number }>,
): ProjectedCanvasNode[] {
  const nodesById = new Map(nodes.map((node) => [node.id, node]));

  return nodes.map((node) => {
    const absolute = positionById.get(node.id);
    if (!absolute) return node;
    const offset = parentOffset(node, nodesById);
    return {
      ...node,
      position: { x: absolute.x - offset.x, y: absolute.y - offset.y },
    };
  });
}

export interface AutoLayoutResult {
  nodes: ProjectedCanvasNode[];
  /** Node ids that were laid out — used to clear stale edge waypoints and
   * scope the post-layout `fitView`. */
  movedNodeIds: string[];
  /** New handle sides of every laid-out node. */
  sidesById: Map<string, HandleSides>;
}

type Positions = Map<string, { x: number; y: number }>;

function topLeft(points: { x: number; y: number }[]) {
  return {
    x: Math.min(...points.map((p) => p.x)),
    y: Math.min(...points.map((p) => p.y)),
  };
}

/** Shifts a fresh layout so the drawing keeps its old top-left corner. */
function anchorPositions(positions: Positions, movable: ProjectedCanvasNode[], nodes: ProjectedCanvasNode[]): Positions {
  const nodesById = new Map(nodes.map((node) => [node.id, node]));
  const before = topLeft(movable.map((node) => absolutePosition(node, nodesById)));
  const after = topLeft([...positions.values()]);
  return new Map(
    [...positions].map(([id, p]) => [
      id,
      { x: p.x - after.x + before.x, y: p.y - after.y + before.y },
    ]),
  );
}

interface Layout {
  positions: Positions;
  sidesById: Map<string, HandleSides>;
}

function snakeLayout(
  movable: ProjectedCanvasNode[],
  edges: WorkflowCanvasEdge[],
): Layout {
  const ids = new Set(movable.map((node) => node.id));
  const placed = placeSnake(
    movable.map((node) => ({ id: node.id, ...resolveNodeSize(node) })),
    edges
      .filter((edge) => ids.has(edge.source) && ids.has(edge.target))
      .map((edge) => ({
        source: edge.source,
        target: edge.target,
        preferred: edge.sourceHandle !== "failure",
      })),
  );
  return {
    positions: new Map([...placed].map(([id, p]) => [id, { x: p.x, y: p.y }])),
    sidesById: new Map(
      [...placed].map(([id, p]) => [id, { income: p.income, outcome: p.outcome }]),
    ),
  };
}

async function elkLayout(
  nodes: ProjectedCanvasNode[],
  edges: WorkflowCanvasEdge[],
  strategy: ElkStrategy,
  selectedNodeIds: string[] | null,
): Promise<Layout> {
  const { graph, movableNodeIds } = buildElkGraph(nodes, edges, { strategy, selectedNodeIds });
  const ELK = (await import("elkjs/lib/elk.bundled.js")).default;
  const result = await new ELK().layout(graph);

  const positions: Positions = new Map();
  for (const child of result.children ?? []) {
    if (!movableNodeIds.has(child.id)) continue;
    if (typeof child.x !== "number" || typeof child.y !== "number") continue;
    positions.set(child.id, { x: child.x, y: child.y });
  }
  const { sides } = ELK_STRATEGIES[strategy];
  return { positions, sidesById: new Map([...movableNodeIds].map((id) => [id, sides])) };
}

/**
 * The only exported entry point for running a layout pass — owns the dynamic
 * `elkjs` import (kept out of the initial bundle; this only ever runs on a
 * user click) and the ELK instance lifecycle.
 */
export async function runAutoLayout(
  nodes: ProjectedCanvasNode[],
  edges: WorkflowCanvasEdge[],
  strategy: AutoLayoutStrategy,
  selectedNodeIds: string[] | null,
): Promise<AutoLayoutResult> {
  const unchanged = { nodes, movedNodeIds: [], sidesById: new Map<string, HandleSides>() };
  // Matches alignCanvasNodes' `targets.length < 2` guard for a *selection*
  // scope; the "lay out everything in view" scope (selectedNodeIds === null)
  // still runs with as few as one node/edge.
  if (selectedNodeIds !== null && selectedNodeIds.length < 2) return unchanged;

  const { movable } = partitionNodes(nodes, edges, selectedNodeIds);
  if (movable.length === 0) return unchanged;

  const { positions, sidesById } =
    strategy === "snake"
      ? snakeLayout(movable, edges)
      : await elkLayout(nodes, edges, strategy, selectedNodeIds);

  return {
    nodes: applyPositions(nodes, anchorPositions(positions, movable, nodes)),
    movedNodeIds: movable.map((node) => node.id),
    sidesById,
  };
}
