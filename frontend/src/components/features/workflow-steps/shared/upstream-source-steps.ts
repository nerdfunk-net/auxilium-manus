import type {
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "@/components/features/workflows/types/workflow-canvas";

export interface UpstreamSourceStep {
  nodeId: string;
  title: string;
  stepKind: string;
  outputKey?: string;
}

const SOURCE_STEP_KIND: Partial<Record<string, string>> = {
  command_output: "run-command",
  rendered_template: "render-jinja-template",
  merged_content: "merge-content",
  comparison_diff: "compare-data",
  filtered_output: "filter-output",
  pyats_snapshot: "get-pyats-snapshot",
  updated_content: "update-content",
};

function readOutputKey(node: PersistedCanvasNode, fallback: string): string {
  const pluginConfig = (node.data.pluginConfig ?? {}) as Record<string, unknown>;
  if (typeof pluginConfig.output_key === "string" && pluginConfig.output_key.trim()) {
    return pluginConfig.output_key.trim();
  }
  return fallback;
}

/** Ids of every step with a path of edges to `nodeId` (its ancestors). */
export function ancestorNodeIds(edges: WorkflowCanvasEdge[], nodeId: string): Set<string> {
  const sourcesByTarget = new Map<string, string[]>();
  for (const edge of edges) {
    sourcesByTarget.set(edge.target, [...(sourcesByTarget.get(edge.target) ?? []), edge.source]);
  }
  const found = new Set<string>();
  const queue = [nodeId];
  while (queue.length > 0) {
    for (const source of sourcesByTarget.get(queue.pop() as string) ?? []) {
      if (!found.has(source)) {
        found.add(source);
        queue.push(source);
      }
    }
  }
  return found;
}

/**
 * The steps of `contentSource`'s producer kind other than `currentNodeId`. With `edges` only the
 * steps upstream of the current one (a downstream or disconnected step has not run for the device
 * yet); without it, every such step on the canvas.
 */
export function listUpstreamSourceSteps(
  nodes: PersistedCanvasNode[],
  contentSource: string,
  currentNodeId: string,
  edges?: WorkflowCanvasEdge[],
): UpstreamSourceStep[] {
  const stepKind = SOURCE_STEP_KIND[contentSource];
  if (!stepKind) {
    return [];
  }

  const ancestors = edges ? ancestorNodeIds(edges, currentNodeId) : null;
  return nodes
    .filter(
      (node) =>
        node.id !== currentNodeId &&
        node.data.kind === stepKind &&
        (ancestors === null || ancestors.has(node.id)),
    )
    .map((node) => ({
      nodeId: node.id,
      title: node.data.title?.trim() || node.id,
      stepKind: node.data.kind,
      outputKey:
        stepKind === "render-jinja-template"
          ? readOutputKey(node, "device_config")
          : stepKind === "get-pyats-snapshot"
            ? readOutputKey(node, "pyats_snapshot")
            : undefined,
    }));
}
