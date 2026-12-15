import type { StaticAttributeDef } from "../types/workflow-persistence";
import type {
  CanvasGroup,
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "../types/workflow-canvas";
import { sanitizeCanvasEdges, sanitizeCanvasNodes } from "./canvas-allow-list";
import { mergeRunInputAttributes } from "./run-input-attributes";

export function canvasPersistPayload(
  allNodes: PersistedCanvasNode[],
  allEdges: WorkflowCanvasEdge[],
  groups: CanvasGroup[],
  staticAttributes: StaticAttributeDef[],
) {
  return {
    canvas_nodes: sanitizeCanvasNodes(allNodes) as unknown as Record<string, unknown>[],
    canvas_edges: sanitizeCanvasEdges(allEdges) as unknown as Record<string, unknown>[],
    canvas_groups: groups as unknown as Record<string, unknown>[],
    static_attributes: mergeRunInputAttributes(allNodes, staticAttributes),
  };
}
