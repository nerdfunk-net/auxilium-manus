"use client";

import { useCallback, useMemo } from "react";

import { deriveRouteOutcomes } from "@/components/features/workflow-steps/route-on-attribute/route-config";
import {
  DEFAULT_RENDER_JINJA_TEMPLATE_CONFIG,
  deriveProducesParsed,
} from "@/components/features/workflow-steps/render-jinja-template/template-config";
import { DEFAULT_GET_FROM_USER_CONFIG } from "@/components/features/workflow-steps/get-from-user/config";
import { DEFAULT_ENCRYPT_ATTRIBUTE_CONFIG } from "@/components/features/workflow-steps/encrypt-attribute/config";
import { DEFAULT_DECRYPT_ATTRIBUTE_CONFIG } from "@/components/features/workflow-steps/decrypt-attribute/config";

import type { StaticAttributeDef } from "../types/workflow-persistence";
import { mergeRunInputAttributes, RUN_PARAM_STEP_KINDS } from "../utils/run-input-attributes";
import {
  BACKGROUND_Z_INDEX,
  DEFAULT_BACKGROUND_CONFIG,
  DEFAULT_LABEL_CONFIG,
  DEFAULT_NOTE_CONFIG,
  NOTE_KIND,
  FOREGROUND_Z_INDEX,
  isCanvasDecorationKind,
  reactFlowTypeForKind,
  STEP_GROUP_KIND,
  type PersistedCanvasNode,
  type StepPayload,
} from "../types/workflow-canvas";
import { groupIdFromNodeId, removeRealNodes, ungroupNode } from "../utils/canvas-group-projection";
import type { UseWorkflowCanvasCoreResult } from "./use-workflow-canvas-core";
import type { UseCanvasGroupsResult } from "./use-canvas-groups";

/**
 * Id for a new node of `kind`: `kind-<count + 1>`, advanced past any id already on the canvas.
 * The count alone is not unique once nodes were deleted (delete `a-1` from `a-1`, `b-2` and the
 * next `b` would be `b-2` again), and two nodes with one id corrupt edges and selection.
 */
export function nextNodeId(kind: string, existing: PersistedCanvasNode[]): string {
  const taken = new Set(existing.map((node) => node.id));
  let index = existing.length + 1;
  while (taken.has(`${kind}-${index}`)) {
    index += 1;
  }
  return `${kind}-${index}`;
}

/** Step-node construction, add/delete/duplicate, node config edits, and
 * workflow-level static attributes — everything that changes which nodes
 * exist or how a single node's own config/content is set. */
export function useCanvasSteps(
  core: UseWorkflowCanvasCoreResult,
  groups: UseCanvasGroupsResult,
) {
  const {
    allNodes,
    allEdges,
    groups: allGroups,
    setAllNodes,
    setAllEdges,
    setGroups,
    setStaticAttributes,
    projected,
    selectNode,
    markDirty,
    layoutHistory,
  } = core;
  const { record: recordLayout } = layoutHistory;
  const { appendToActiveGroup, handleAddContainerGroup } = groups;

  const handleNodeConfigChange = useCallback(
    (nodeId: string, config: Record<string, unknown>) => {
      let nextNodes: PersistedCanvasNode[] = allNodes;

      // A decoration's size is layout, and the config panel can change it too.
      const target = allNodes.find((n) => n.id === nodeId);
      if (
        target &&
        isCanvasDecorationKind(target.data.kind) &&
        ((typeof config.width === "number" && config.width !== target.width) ||
          (typeof config.height === "number" && config.height !== target.height))
      ) {
        recordLayout([nodeId], `config:${nodeId}`);
      }

      setAllNodes((current) => {
        nextNodes = current.map((n) => {
          if (n.id !== nodeId) {
            return n;
          }
          const nextData = { ...n.data, pluginConfig: config };
          if (n.data.kind === "route-on-attribute") {
            nextData.outcomes = deriveRouteOutcomes(config);
          }
          if (n.data.kind === "render-jinja-template") {
            nextData.producesParsed = deriveProducesParsed(config);
          }
          if (isCanvasDecorationKind(n.data.kind)) {
            const width =
              typeof config.width === "number" ? config.width : (n.width ?? 0);
            const height =
              typeof config.height === "number" ? config.height : (n.height ?? 0);
            return {
              ...n,
              width,
              height,
              zIndex:
                n.data.kind === "background"
                  ? BACKGROUND_Z_INDEX
                  : FOREGROUND_Z_INDEX,
              style: { ...n.style, width, height },
              data: nextData,
            };
          }
          return { ...n, data: nextData };
        });
        return nextNodes;
      });

      if (
        nextNodes.some((n) => n.id === nodeId && RUN_PARAM_STEP_KINDS.includes(n.data.kind))
      ) {
        setStaticAttributes((current) => mergeRunInputAttributes(nextNodes, current));
      }
      markDirty();
    },
    [allNodes, setAllNodes, setStaticAttributes, markDirty, recordLayout],
  );

  const buildStepNode = useCallback(
    (step: StepPayload, id: string, position: { x: number; y: number }): PersistedCanvasNode => {
      const isRenderJinja = step.kind === "render-jinja-template";
      const isUpdateAttribute = step.kind === "update-attribute";
      const isEncryptAttribute = step.kind === "encrypt-attribute";
      const isDecryptAttribute = step.kind === "decrypt-attribute";
      const isLabel = step.kind === "label";
      const isNote = step.kind === NOTE_KIND;
      const isBackground = step.kind === "background";
      const isGetFromUser = step.kind === "get-from-user";

      let pluginConfig: Record<string, unknown> | undefined;
      if (isRenderJinja) {
        pluginConfig = { ...DEFAULT_RENDER_JINJA_TEMPLATE_CONFIG };
      } else if (isUpdateAttribute) {
        pluginConfig = { attributes: [] };
      } else if (isEncryptAttribute) {
        pluginConfig = { ...DEFAULT_ENCRYPT_ATTRIBUTE_CONFIG };
      } else if (isDecryptAttribute) {
        pluginConfig = { ...DEFAULT_DECRYPT_ATTRIBUTE_CONFIG };
      } else if (isLabel) {
        pluginConfig = { ...DEFAULT_LABEL_CONFIG };
      } else if (isNote) {
        pluginConfig = { ...DEFAULT_NOTE_CONFIG };
      } else if (isBackground) {
        pluginConfig = { ...DEFAULT_BACKGROUND_CONFIG };
      } else if (isGetFromUser) {
        pluginConfig = { ...DEFAULT_GET_FROM_USER_CONFIG };
      }

      const producesParsed = isRenderJinja
        ? deriveProducesParsed(DEFAULT_RENDER_JINJA_TEMPLATE_CONFIG)
        : step.producesParsed;

      const nodeType = reactFlowTypeForKind(step.kind);
      const width =
        typeof pluginConfig?.width === "number" ? pluginConfig.width : undefined;
      const height =
        typeof pluginConfig?.height === "number" ? pluginConfig.height : undefined;

      return {
        id,
        type: nodeType,
        position,
        zIndex: isBackground ? BACKGROUND_Z_INDEX : FOREGROUND_Z_INDEX,
        ...(width != null && height != null
          ? { width, height, style: { width, height } }
          : {}),
        data: {
          kind: step.kind,
          stepUuid: crypto.randomUUID(),
          title: step.title,
          overview: step.overview,
          description: step.description,
          artifactType: step.artifactType,
          requires: step.requires,
          requiresParsed: step.requiresParsed,
          produces: step.produces,
          producesParsed,
          consumes: step.consumes,
          outcomes: step.outcomes,
          ...(pluginConfig ? { pluginConfig } : {}),
        },
      } as PersistedCanvasNode;
    },
    [],
  );

  const handleAddStep = useCallback(
    (step: StepPayload) => {
      const nextIndex = allNodes.length + 1;
      if (step.kind === STEP_GROUP_KIND) {
        handleAddContainerGroup({ x: 160 + nextIndex * 44, y: 460 });
        return;
      }
      const id = nextNodeId(step.kind, allNodes);
      const node = buildStepNode(step, id, { x: 160 + nextIndex * 44, y: 460 });
      setAllNodes((currentNodes) => [...currentNodes, node]);
      if (step.kind === "get-from-user") {
        setStaticAttributes((current) => mergeRunInputAttributes([node], current));
      }
      appendToActiveGroup(id);
      selectNode(id);
      markDirty();
    },
    [allNodes, buildStepNode, setAllNodes, setStaticAttributes, appendToActiveGroup, handleAddContainerGroup, selectNode, markDirty],
  );

  const handleAddStepAtPosition = useCallback(
    (step: StepPayload, position: { x: number; y: number }) => {
      if (step.kind === STEP_GROUP_KIND) {
        handleAddContainerGroup(position);
        return;
      }
      const id = nextNodeId(step.kind, allNodes);
      const node = buildStepNode(step, id, position);
      setAllNodes((currentNodes) => [...currentNodes, node]);
      if (step.kind === "get-from-user") {
        setStaticAttributes((current) => mergeRunInputAttributes([node], current));
      }
      appendToActiveGroup(id);
      selectNode(id);
      markDirty();
    },
    [allNodes, buildStepNode, setAllNodes, setStaticAttributes, appendToActiveGroup, handleAddContainerGroup, selectNode, markDirty],
  );

  const handleDeleteNodes = useCallback(
    (nodeIds: string[]) => {
      const realIds = nodeIds.filter((id) => !groupIdFromNodeId(id));
      const groupIds = nodeIds
        .map((id) => groupIdFromNodeId(id))
        .filter((id): id is string => id !== null);

      let nextAllNodes = allNodes;
      let nextAllEdges = allEdges;
      let nextGroups = allGroups;

      if (realIds.length > 0) {
        const result = removeRealNodes(nextAllNodes, nextAllEdges, nextGroups, realIds);
        nextAllNodes = result.nodes;
        nextAllEdges = result.edges;
        nextGroups = result.groups;
      }
      for (const groupId of groupIds) {
        nextGroups = ungroupNode(nextGroups, groupId);
      }

      setAllNodes(nextAllNodes);
      setAllEdges(nextAllEdges);
      setGroups(nextGroups);
      selectNode(null);
      markDirty();
    },
    [allNodes, allEdges, allGroups, setAllNodes, setAllEdges, setGroups, selectNode, markDirty],
  );

  const handleDeleteEdge = useCallback(
    (edgeId: string) => {
      const proxy = projected.edges.find((e) => e.id === edgeId);
      const realId = proxy?.data?.realEdgeId ?? edgeId;
      setAllEdges((current) => current.filter((e) => e.id !== realId));
      selectNode(null);
      markDirty();
    },
    [projected.edges, setAllEdges, selectNode, markDirty],
  );

  const handleDuplicateNode = useCallback(
    (nodeId: string) => {
      const source = allNodes.find((n) => n.id === nodeId);
      if (!source) return;
      const newId = nextNodeId(source.data.kind, allNodes);
      setAllNodes((current) => [
        ...current.map((n) => (n.id === nodeId ? { ...n, selected: false } : n)),
        {
          ...source,
          id: newId,
          position: { x: source.position.x + 32, y: source.position.y + 32 },
          selected: true,
          data: { ...source.data, stepUuid: crypto.randomUUID() },
        },
      ]);
      selectNode(newId);
      markDirty();
    },
    [allNodes, setAllNodes, selectNode, markDirty],
  );

  const handleStaticAttributesChange = useCallback(
    (next: StaticAttributeDef[]) => {
      setStaticAttributes(next);
      markDirty();
    },
    [setStaticAttributes, markDirty],
  );

  return useMemo(
    () => ({
      buildStepNode,
      handleNodeConfigChange,
      handleAddStep,
      handleAddStepAtPosition,
      handleDeleteNodes,
      handleDeleteEdge,
      handleDuplicateNode,
      handleStaticAttributesChange,
    }),
    [
      buildStepNode,
      handleNodeConfigChange,
      handleAddStep,
      handleAddStepAtPosition,
      handleDeleteNodes,
      handleDeleteEdge,
      handleDuplicateNode,
      handleStaticAttributesChange,
    ],
  );
}

export type UseCanvasStepsResult = ReturnType<typeof useCanvasSteps>;
