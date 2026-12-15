import type {
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "../types/workflow-canvas";

/**
 * Stored canvas JSON is untyped on the backend, and React Flow spreads some node
 * and edge fields (`domAttributes`, `style`, `className`, ...) onto the DOM. Only
 * the fields below may pass through load and save; everything else is dropped.
 * See doc/OPEN_TODOS.md "Stored canvas JSON is spread onto the DOM".
 */
const NODE_FIELDS = [
  "id",
  "type",
  "position",
  "parentId",
  "width",
  "height",
  "zIndex",
  "data",
  "selected",
  "measured",
] as const;

const EDGE_FIELDS = [
  "id",
  "type",
  "source",
  "target",
  "sourceHandle",
  "targetHandle",
  "data",
  "selected",
] as const;

type Row = Record<string, unknown>;

function isRow(value: unknown): value is Row {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Only numeric width/height survive from `style` (decorations are sized through it). */
function sanitizeStyle(style: unknown): Row | undefined {
  if (!isRow(style)) return undefined;
  const out: Row = {};
  if (typeof style.width === "number") out.width = style.width;
  if (typeof style.height === "number") out.height = style.height;
  return Object.keys(out).length > 0 ? out : undefined;
}

function pick(source: Row, fields: readonly string[]): Row {
  const out: Row = {};
  for (const field of fields) {
    if (field in source) out[field] = source[field];
  }
  return out;
}

function hasOnlyAllowed(source: Row, fields: readonly string[]): boolean {
  return Object.keys(source).every((key) => fields.includes(key));
}

export function sanitizeCanvasNode(node: PersistedCanvasNode): PersistedCanvasNode {
  const row = node as unknown as Row;
  const style = sanitizeStyle(row.style);
  const styleIsClean =
    row.style === undefined ||
    (style !== undefined &&
      isRow(row.style) &&
      Object.keys(row.style).length === Object.keys(style).length);
  if (styleIsClean && hasOnlyAllowed(row, [...NODE_FIELDS, "style"])) return node;
  const out = pick(row, NODE_FIELDS);
  if (style) out.style = style;
  return out as unknown as PersistedCanvasNode;
}

export function sanitizeCanvasEdge(edge: WorkflowCanvasEdge): WorkflowCanvasEdge {
  const row = edge as unknown as Row;
  if (hasOnlyAllowed(row, EDGE_FIELDS)) return edge;
  return pick(row, EDGE_FIELDS) as unknown as WorkflowCanvasEdge;
}

export function sanitizeCanvasNodes(
  nodes: PersistedCanvasNode[],
): PersistedCanvasNode[] {
  return nodes.map(sanitizeCanvasNode);
}

export function sanitizeCanvasEdges(
  edges: WorkflowCanvasEdge[],
): WorkflowCanvasEdge[] {
  return edges.map(sanitizeCanvasEdge);
}

/** Untyped variants for JSON that has not been cast to canvas types yet (import files). */
export function sanitizeCanvasNodeRows(
  rows: Record<string, unknown>[],
): Record<string, unknown>[] {
  return sanitizeCanvasNodes(rows as unknown as PersistedCanvasNode[]) as unknown as Record<
    string,
    unknown
  >[];
}

export function sanitizeCanvasEdgeRows(
  rows: Record<string, unknown>[],
): Record<string, unknown>[] {
  return sanitizeCanvasEdges(rows as unknown as WorkflowCanvasEdge[]) as unknown as Record<
    string,
    unknown
  >[];
}
