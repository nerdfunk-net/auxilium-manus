import type { Capability } from "@/lib/capability-types";

import { DEFAULT_GET_FROM_USER_CONFIG } from "@/components/features/workflow-steps/get-from-user/config";
import type { PluginDefinition } from "../types/plugin-registry";
import {
  BACKGROUND_Z_INDEX,
  DEFAULT_BACKGROUND_CONFIG,
  DEFAULT_LABEL_CONFIG,
  DEFAULT_NOTE_CONFIG,
  FOREGROUND_Z_INDEX,
  NOTE_KIND,
  reactFlowTypeForKind,
  type PersistedCanvasNode,
  type WorkflowCanvasEdge,
} from "../types/workflow-canvas";
import { sanitizeCanvasEdge, sanitizeCanvasNode } from "./canvas-allow-list";
import { normalizeLabelConfig } from "./label-config";
import { normalizeNoteConfig } from "./note-config";

/** Size + config defaults of the resizable decorations, keyed by kind. */
const DECORATION_DEFAULTS = new Map<string, { width: number; height: number }>([
  ["label", DEFAULT_LABEL_CONFIG],
  [NOTE_KIND, DEFAULT_NOTE_CONFIG],
  ["background", DEFAULT_BACKGROUND_CONFIG],
]);

/** Decorations whose saved config is clamped on load (see note-config.ts / label-config.ts). */
const DECORATION_NORMALIZERS = new Map<
  string,
  (config: Record<string, unknown> | undefined) => Record<string, unknown>
>([
  ["label", (config) => ({ ...normalizeLabelConfig(config) })],
  [NOTE_KIND, (config) => ({ ...normalizeNoteConfig(config) })],
]);

type LegacyNodeData = PersistedCanvasNode["data"] & {
  mandatoryInputs?: { name: string; dataType?: string }[];
  portOrientation?: "horizontal" | "vertical";
};

function applyPluginDefaults(
  data: PersistedCanvasNode["data"],
  plugin: PluginDefinition,
): { data: PersistedCanvasNode["data"]; changed: boolean } {
  const next = { ...data };
  let changed = false;

  if (!next.requires?.length && plugin.requires.length > 0) {
    next.requires = plugin.requires as Capability[];
    changed = true;
  }
  if (!next.requiresParsed?.length && plugin.requires_parsed.length > 0) {
    next.requiresParsed = plugin.requires_parsed;
    changed = true;
  }
  if (!next.produces?.length && plugin.produces.length > 0) {
    next.produces = plugin.produces as Capability[];
    changed = true;
  }
  if (!next.producesParsed?.length && plugin.produces_parsed.length > 0) {
    next.producesParsed = plugin.produces_parsed;
    changed = true;
  }
  if (!next.consumes?.length && plugin.consumes.length > 0) {
    next.consumes = plugin.consumes as Capability[];
    changed = true;
  }
  if (!next.outcomes?.length && plugin.outcomes.length > 0) {
    next.outcomes = plugin.outcomes.map((outcome) => ({ name: outcome.name }));
    changed = true;
  }
  if (!next.artifactType && plugin.artifact_type) {
    next.artifactType = plugin.artifact_type;
    changed = true;
  }
  if (!next.overview) {
    next.overview = plugin.overview;
    changed = true;
  }

  return { data: next, changed };
}

/**
 * Upgrade persisted canvas JSON from the legacy IO-handle model to capability fields.
 */
export function migrateCanvasState(
  nodes: PersistedCanvasNode[],
  edges: WorkflowCanvasEdge[],
  plugins: PluginDefinition[],
): {
  nodes: PersistedCanvasNode[];
  edges: WorkflowCanvasEdge[];
  migrated: boolean;
} {
  const pluginById = new Map(plugins.map((plugin) => [plugin.id, plugin]));
  let migrated = false;

  const migratedNodes = nodes.map((rawNode) => {
    const node = sanitizeCanvasNode(rawNode);
    if (node !== rawNode) migrated = true;
    const legacyData = node.data as LegacyNodeData;
    let data = { ...legacyData };
    let nodeChanged = false;

    if ("mandatoryInputs" in legacyData) {
      const rest = { ...legacyData };
      delete rest.mandatoryInputs;
      data = rest;
      nodeChanged = true;
    }

    if ("portOrientation" in legacyData) {
      const rest = { ...data } as LegacyNodeData;
      const legacyOrientation = rest.portOrientation;
      delete rest.portOrientation;
      if (!rest.incomeHandleSide && !rest.outcomeHandleSide) {
        if (legacyOrientation === "vertical") {
          rest.incomeHandleSide = "top";
          rest.outcomeHandleSide = "bottom";
        } else {
          rest.incomeHandleSide = "left";
          rest.outcomeHandleSide = "right";
        }
      }
      data = rest;
      nodeChanged = true;
    }

    const plugin = pluginById.get(data.kind);
    if (plugin) {
      const result = applyPluginDefaults(data, plugin);
      data = result.data;
      nodeChanged = nodeChanged || result.changed;
    }

    const expectedType = reactFlowTypeForKind(data.kind);
    let nextNode: PersistedCanvasNode = nodeChanged
      ? ({ ...node, data } as PersistedCanvasNode)
      : node;

    if (nextNode.type !== expectedType) {
      nextNode = { ...nextNode, type: expectedType } as PersistedCanvasNode;
      nodeChanged = true;
    }

    // A node nested inside a background (parentId set) deliberately has no
    // explicit zIndex — see use-canvas-node-changes.ts's handleNodesChange,
    // which sets it to `undefined` on attach so React Flow's own parent/child
    // stacking applies instead of a manual foreground value. Only a
    // non-parented, non-background node is expected to carry
    // FOREGROUND_Z_INDEX.
    const desiredZ =
      nextNode.type === "backgroundNode"
        ? BACKGROUND_Z_INDEX
        : nextNode.parentId
          ? undefined
          : FOREGROUND_Z_INDEX;
    if (nextNode.zIndex !== desiredZ) {
      nextNode = { ...nextNode, zIndex: desiredZ };
      nodeChanged = true;
    }

    const defaults = data.kind ? DECORATION_DEFAULTS.get(data.kind) : undefined;
    if (defaults) {
      const normalize = data.kind
        ? DECORATION_NORMALIZERS.get(data.kind)
        : undefined;
      const config = normalize
        ? { ...(data.pluginConfig ?? {}), ...normalize(data.pluginConfig) }
        : { ...defaults, ...(data.pluginConfig ?? {}) };
      const width =
        typeof config.width === "number" ? config.width : defaults.width;
      const height =
        typeof config.height === "number" ? config.height : defaults.height;
      if (
        nextNode.width !== width ||
        nextNode.height !== height ||
        !data.pluginConfig
      ) {
        nextNode = {
          ...nextNode,
          width,
          height,
          style: { ...nextNode.style, width, height },
          data: { ...nextNode.data, pluginConfig: config },
        };
        nodeChanged = true;
      }
    }

    if (data.kind === "get-from-user") {
      const existingParam =
        typeof data.pluginConfig?.device_param === "string"
          ? data.pluginConfig.device_param.trim()
          : "";
      if (!existingParam) {
        // Spread order lets a saved blank value win, so set the default last.
        const config = {
          ...DEFAULT_GET_FROM_USER_CONFIG,
          ...(data.pluginConfig ?? {}),
          device_param: DEFAULT_GET_FROM_USER_CONFIG.device_param,
        };
        nextNode = {
          ...nextNode,
          data: { ...nextNode.data, pluginConfig: config },
        };
        nodeChanged = true;
      }
    }

    if (nodeChanged) {
      migrated = true;
      return nextNode;
    }

    return node;
  });

  const migratedEdges = edges.map((rawEdge) => {
    const edge = sanitizeCanvasEdge(rawEdge);
    if (edge !== rawEdge) migrated = true;
    let nextEdge = edge;
    let edgeChanged = false;

    const legacyEdgeStyle = (edge.data as { edgeStyle?: string } | undefined)
      ?.edgeStyle;
    if (legacyEdgeStyle === "smooth") {
      nextEdge = {
        ...nextEdge,
        data: { ...nextEdge.data, edgeStyle: "bezier" },
      };
      edgeChanged = true;
    }

    const targetNode = migratedNodes.find((node) => node.id === edge.target);
    const requires = targetNode?.data.requires ?? [];
    if (
      requires.length > 0 &&
      nextEdge.targetHandle &&
      nextEdge.targetHandle !== "input"
    ) {
      nextEdge = { ...nextEdge, targetHandle: "input" };
      edgeChanged = true;
    }

    if (edgeChanged) {
      migrated = true;
      return nextEdge;
    }

    return edge;
  });

  return { nodes: migratedNodes, edges: migratedEdges, migrated };
}
