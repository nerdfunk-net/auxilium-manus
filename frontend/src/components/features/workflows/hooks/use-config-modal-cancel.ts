import { useCallback, useEffect, useMemo, useRef } from "react";

import type { Dispatch, SetStateAction } from "react";

import type { CanvasGroup, PersistedCanvasNode } from "../types/workflow-canvas";
import type { StaticAttributeDef } from "../types/workflow-persistence";
import { groupIdFromNodeId } from "../utils/canvas-group-projection";
import { useWorkflowBuilderStore, type WorkflowStatus } from "./use-workflow-builder-store";

interface ConfigModalSnapshot {
  nodeId: string;
  node: PersistedCanvasNode | null;
  group: CanvasGroup | null;
  staticAttributes: StaticAttributeDef[];
  wasDirty: boolean;
  workflowStatus: WorkflowStatus;
}

interface CanvasSlice {
  allNodes: PersistedCanvasNode[];
  groups: CanvasGroup[];
  staticAttributes: StaticAttributeDef[];
  setAllNodes: Dispatch<SetStateAction<PersistedCanvasNode[]>>;
  setGroups: Dispatch<SetStateAction<CanvasGroup[]>>;
  setStaticAttributes: Dispatch<SetStateAction<StaticAttributeDef[]>>;
}

/** Plain-data comparison; the seed baseline is a rebuilt object, so references cannot be used. */
function differs(a: unknown, b: unknown): boolean {
  return a !== b && JSON.stringify(a) !== JSON.stringify(b);
}

/** Cancel support for the step config modal. Panels edit the canvas live, so this keeps the
 * state of the opened node (and the canvas-level run inputs) from open time and puts it back.
 * Edges are never changed by a config edit, so they are not part of the snapshot. */
export function useConfigModalCancel(
  configModalNodeId: string | null,
  canvas: CanvasSlice,
): { cancel: () => void; markSeeded: () => void } {
  const { allNodes, groups, staticAttributes, setAllNodes, setGroups, setStaticAttributes } =
    canvas;
  const latest = useRef({ allNodes, groups, staticAttributes });
  const snapshot = useRef<ConfigModalSnapshot | null>(null);
  const seedPending = useRef(false);

  // Declared first so the other effects of the same commit read the current canvas.
  useEffect(() => {
    latest.current = { allNodes, groups, staticAttributes };
  }, [allNodes, groups, staticAttributes]);

  // Taken after the first render of an opened modal; cleared when it closes.
  useEffect(() => {
    if (configModalNodeId === null) {
      snapshot.current = null;
      seedPending.current = false;
      return;
    }
    if (snapshot.current?.nodeId === configModalNodeId) return;
    const groupId = groupIdFromNodeId(configModalNodeId);
    snapshot.current = {
      nodeId: configModalNodeId,
      node: latest.current.allNodes.find((n) => n.id === configModalNodeId) ?? null,
      group: groupId ? (latest.current.groups.find((g) => g.id === groupId) ?? null) : null,
      staticAttributes: latest.current.staticAttributes,
      wasDirty: useWorkflowBuilderStore.getState().isDirty,
      workflowStatus: useWorkflowBuilderStore.getState().workflowStatus,
    };
  }, [configModalNodeId]);

  // A seed wrote derived defaults: make them part of the baseline (config-derived data only,
  // so a title or handle edit made earlier on the General tab is still cancelled). The seed is
  // written from a child effect, so this effect can first run on the render before it lands;
  // it stays pending until the node's config differs from the baseline's.
  useEffect(() => {
    const snap = snapshot.current;
    if (!seedPending.current || !snap || !snap.node) return;
    const current = allNodes.find((n) => n.id === snap.nodeId);
    if (!current || current.data.pluginConfig === snap.node.data.pluginConfig) return;
    seedPending.current = false;
    snap.node = {
      ...snap.node,
      data: {
        ...snap.node.data,
        // Copied, so a later in-place change of the live node cannot move the baseline.
        pluginConfig: structuredClone(current.data.pluginConfig),
        outcomes: structuredClone(current.data.outcomes),
        producesParsed: structuredClone(current.data.producesParsed),
      },
    };
    snap.staticAttributes = structuredClone(staticAttributes);
    snap.wasDirty = true;
    snap.workflowStatus = useWorkflowBuilderStore.getState().workflowStatus;
  }, [allNodes, staticAttributes]);

  const markSeeded = useCallback(() => {
    seedPending.current = true;
  }, []);

  const cancel = useCallback(() => {
    const snap = snapshot.current;
    if (!snap) return;
    const { allNodes: nodes, groups: currentGroups, staticAttributes: attrs } = latest.current;
    const nodeChanged =
      snap.node !== null && differs(nodes.find((n) => n.id === snap.nodeId), snap.node);
    const groupChanged =
      snap.group !== null && differs(currentGroups.find((g) => g.id === snap.group?.id), snap.group);
    const attrsChanged = differs(attrs, snap.staticAttributes);
    if (!nodeChanged && !groupChanged && !attrsChanged) return;

    if (nodeChanged && snap.node) {
      const restored = snap.node;
      setAllNodes((current) => current.map((n) => (n.id === restored.id ? restored : n)));
    }
    if (groupChanged && snap.group) {
      const restored = snap.group;
      setGroups((current) => current.map((g) => (g.id === restored.id ? restored : g)));
    }
    if (attrsChanged) setStaticAttributes(snap.staticAttributes);
    if (!snap.wasDirty) useWorkflowBuilderStore.getState().markClean(snap.workflowStatus);
  }, [setAllNodes, setGroups, setStaticAttributes]);

  return useMemo(() => ({ cancel, markSeeded }), [cancel, markSeeded]);
}
