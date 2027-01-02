"use client";

import { useCallback, useMemo, useRef, useState } from "react";

import {
  type EdgeStyle,
  type HandleSide,
  type WorkflowEdgeData,
} from "../types/workflow-canvas";
import { resolveContainment } from "../utils/canvas-containment";
import {
  GROUP_NODE_HEIGHT,
  GROUP_NODE_WIDTH,
  groupIdFromNodeId,
  groupNodeId,
} from "../utils/canvas-group-projection";
import type { EdgeAlignment } from "@/components/shared/align/align-boxes";

import { alignCanvasNodes } from "../utils/node-alignment";
import { runAutoLayout, type AutoLayoutStrategy } from "../utils/auto-layout";
import type { UseWorkflowCanvasCoreResult } from "./use-workflow-canvas-core";

/**
 * Edge styling/labels, node title and handle-side editing, node alignment,
 * and auto-layout — everything that repositions or restyles existing canvas
 * content without changing which nodes/edges/groups exist.
 */
export function useCanvasLayout(core: UseWorkflowCanvasCoreResult) {
  const {
    projected,
    allNodes,
    setAllNodes,
    setAllEdges,
    setGroups,
    markDirty,
    requestFitView,
    toast,
    canvasGenerationRef,
    layoutHistory,
  } = core;
  const { record: recordLayout, getRevision } = layoutHistory;

  const [isAutoLayoutRunning, setIsAutoLayoutRunning] = useState(false);

  const handleEdgeStyleChange = useCallback(
    (edgeId: string, style: EdgeStyle) => {
      const proxy = projected.edges.find((e) => e.id === edgeId);
      const realId = proxy?.data?.realEdgeId ?? edgeId;
      setAllEdges((current) =>
        current.map((e) =>
          e.id !== realId ? e : { ...e, data: { ...e.data, edgeStyle: style } },
        ),
      );
      markDirty();
    },
    [projected.edges, setAllEdges, markDirty],
  );

  const updateEdgeData = useCallback(
    (edgeId: string, patch: Partial<WorkflowEdgeData>) => {
      const proxy = projected.edges.find((e) => e.id === edgeId);
      const realId = proxy?.data?.realEdgeId ?? edgeId;
      setAllEdges((current) =>
        current.map((e) => (e.id !== realId ? e : { ...e, data: { ...e.data, ...patch } })),
      );
      markDirty();
    },
    [projected.edges, setAllEdges, markDirty],
  );

  const handleEdgeLabelChange = useCallback(
    (edgeId: string, label: string) => updateEdgeData(edgeId, { label }),
    [updateEdgeData],
  );

  const handleEdgeStartLabelChange = useCallback(
    (edgeId: string, startLabel: string) => updateEdgeData(edgeId, { startLabel }),
    [updateEdgeData],
  );

  const handleEdgeEndLabelChange = useCallback(
    (edgeId: string, endLabel: string) => updateEdgeData(edgeId, { endLabel }),
    [updateEdgeData],
  );

  const handleEdgeLabelBoldChange = useCallback(
    (edgeId: string, labelBold: boolean) => updateEdgeData(edgeId, { labelBold }),
    [updateEdgeData],
  );

  const handleEdgeLabelFontSizeChange = useCallback(
    (edgeId: string, labelFontSize: number) => updateEdgeData(edgeId, { labelFontSize }),
    [updateEdgeData],
  );

  const handleNodeTitleChange = useCallback(
    (nodeId: string, title: string) => {
      setAllNodes((current) =>
        current.map((n) =>
          n.id !== nodeId ? n : { ...n, data: { ...n.data, title } },
        ),
      );
      markDirty();
    },
    [setAllNodes, markDirty],
  );

  const handleNodeDisabledChange = useCallback(
    (nodeId: string, disabled: boolean) => {
      setAllNodes((current) =>
        current.map((n) =>
          n.id !== nodeId ? n : { ...n, data: { ...n.data, disabled } },
        ),
      );
      markDirty();
    },
    [setAllNodes, markDirty],
  );

  const handleNodesDisabledChange = useCallback(
    (nodeIds: string[], disabled: boolean) => {
      const targets = new Set(nodeIds);
      setAllNodes((current) =>
        current.map((n) =>
          targets.has(n.id) ? { ...n, data: { ...n.data, disabled } } : n,
        ),
      );
      markDirty();
    },
    [setAllNodes, markDirty],
  );

  const handleIncomeHandleSideChange = useCallback(
    (nodeId: string, side: HandleSide) => {
      // The synthetic Group node isn't in `allNodes` — its handle sides live
      // on the CanvasGroup instead, same as position/selected above.
      recordLayout([nodeId]);
      const groupId = groupIdFromNodeId(nodeId);
      if (groupId) {
        setGroups((current) =>
          current.map((g) => {
            if (g.id !== groupId) return g;
            const previousIncomeSide = g.incomeHandleSide ?? "left";
            const outcomeSide = g.outcomeHandleSide ?? "right";
            return {
              ...g,
              incomeHandleSide: side,
              outcomeHandleSide: outcomeSide === side ? previousIncomeSide : outcomeSide,
            };
          }),
        );
        markDirty();
        return;
      }

      setAllNodes((current) =>
        current.map((n) => {
          if (n.id !== nodeId) return n;
          const previousIncomeSide = n.data.incomeHandleSide ?? "left";
          const outcomeSide = n.data.outcomeHandleSide ?? "right";
          return {
            ...n,
            data: {
              ...n.data,
              incomeHandleSide: side,
              outcomeHandleSide: outcomeSide === side ? previousIncomeSide : outcomeSide,
            },
          };
        }),
      );
      markDirty();
    },
    [setAllNodes, setGroups, markDirty, recordLayout],
  );

  const handleOutcomeHandleSideChange = useCallback(
    (nodeId: string, side: HandleSide) => {
      recordLayout([nodeId]);
      const groupId = groupIdFromNodeId(nodeId);
      if (groupId) {
        setGroups((current) =>
          current.map((g) => (g.id !== groupId ? g : { ...g, outcomeHandleSide: side })),
        );
        markDirty();
        return;
      }

      setAllNodes((current) =>
        current.map((n) =>
          n.id !== nodeId ? n : { ...n, data: { ...n.data, outcomeHandleSide: side } },
        ),
      );
      markDirty();
    },
    [setAllNodes, setGroups, markDirty, recordLayout],
  );

  const handleAlignNodes = useCallback(
    (nodeIds: string[], alignment: EdgeAlignment) => {
      const aligned = alignCanvasNodes(projected.nodes, nodeIds, alignment);
      // A selection of fewer than two (or already aligned nodes) moves nothing: don't flag
      // the workflow as having unsaved changes.
      const anyMoved = aligned.some(
        (n, index) =>
          n.position.x !== projected.nodes[index].position.x ||
          n.position.y !== projected.nodes[index].position.y,
      );
      if (!anyMoved) return;
      recordLayout(nodeIds);
      const positionById = new Map(aligned.map((n) => [n.id, n.position]));

      setAllNodes((current) =>
        current.map((n) =>
          positionById.has(n.id) ? { ...n, position: positionById.get(n.id)! } : n,
        ),
      );
      setGroups((current) =>
        current.map((g) => {
          const syntheticId = groupNodeId(g.id);
          return positionById.has(syntheticId)
            ? { ...g, position: positionById.get(syntheticId)! }
            : g;
        }),
      );
      markDirty();
    },
    [projected.nodes, setAllNodes, setGroups, markDirty, recordLayout],
  );

  // Passes are asynchronous and write positions by node id: only the latest one may write, and
  // only onto the canvas it was computed from.
  const latestPassRef = useRef(0);

  const handleAutoLayout = useCallback(
    async (
      strategy: AutoLayoutStrategy,
      { record = true }: { record?: boolean } = {},
    ) => {
      setIsAutoLayoutRunning(true);
      const pass = ++latestPassRef.current;
      const generation = canvasGenerationRef.current;
      const revision = getRevision();
      // Also stale once the user moved something: the result was computed without that move.
      const isStale = () =>
        pass !== latestPassRef.current ||
        generation !== canvasGenerationRef.current ||
        revision !== getRevision();
      try {
        const result = await runAutoLayout(projected.nodes, projected.edges, strategy);
        if (isStale() || result.movedNodeIds.length === 0) {
          return;
        }
        const movedIds = new Set(result.movedNodeIds);
        const positionById = new Map(result.nodes.map((n) => [n.id, n.position]));

        setAllNodes((current) => {
          const withNewPositions = current.map((n) => {
            const position = positionById.get(n.id);
            if (!movedIds.has(n.id) || !position) return n;
            const sides = result.sidesById.get(n.id);
            if (!sides) return { ...n, position };
            return {
              ...n,
              position,
              data: {
                ...n.data,
                incomeHandleSide: sides.income,
                outcomeHandleSide: sides.outcome,
              },
            };
          });
          // Re-resolve background containment per moved node, same as the
          // drag-end path in handleNodesChange — a step relaid out
          // into/out of a background must not keep a stale parentId.
          let next = withNewPositions;
          for (const id of movedIds) {
            const node = next.find((n) => n.id === id);
            if (!node) continue;
            const { parentId, position } = resolveContainment(node, next);
            next = next.map((n) => (n.id === id ? { ...n, parentId, position } : n));
          }
          return next;
        });

        setGroups((current) =>
          current.map((g) => {
            const syntheticId = groupNodeId(g.id);
            const position = positionById.get(syntheticId);
            if (!position) return g;
            // Same re-resolve as steps above: a group laid out into/out of a
            // background must not keep a stale parentId. Layout never moves
            // backgrounds, so the pre-layout `allNodes` is accurate for them.
            const { parentId, position: resolved } = resolveContainment(
              { id: syntheticId, position, parentId: g.parentId, width: GROUP_NODE_WIDTH, height: GROUP_NODE_HEIGHT },
              allNodes,
            );
            const sides = result.sidesById.get(syntheticId);
            return {
              ...g,
              parentId,
              position: resolved,
              ...(sides
                ? { incomeHandleSide: sides.income, outcomeHandleSide: sides.outcome }
                : {}),
            };
          }),
        );

        // Manual bends no longer make geometric sense once either endpoint
        // moved. Resolved against `projected.edges` (not `allEdges` directly)
        // so a group-boundary proxy edge whose *synthetic* group-node
        // endpoint moved still maps back to its real edge id.
        const touchedRealEdgeIds = new Set(
          projected.edges
            .filter((e) => movedIds.has(e.source) || movedIds.has(e.target))
            .map((e) => e.data?.realEdgeId ?? e.id),
        );
        // Before the first state write is applied, so this still captures the old layout.
        if (record) recordLayout([...movedIds, ...touchedRealEdgeIds]);
        setAllEdges((current) =>
          current.map((e) =>
            touchedRealEdgeIds.has(e.id)
              ? { ...e, data: { ...e.data, waypoints: undefined } }
              : e,
          ),
        );

        requestFitView(result.movedNodeIds);
        markDirty();
      } catch {
        if (isStale()) return;
        toast({
          title: "Auto layout failed",
          description: "Could not lay out the canvas. Nothing was moved.",
          variant: "destructive",
        });
      } finally {
        if (pass === latestPassRef.current) setIsAutoLayoutRunning(false);
      }
    },
    [
      projected.nodes,
      projected.edges,
      allNodes,
      setAllNodes,
      setAllEdges,
      setGroups,
      requestFitView,
      markDirty,
      toast,
      canvasGenerationRef,
      recordLayout,
      getRevision,
    ],
  );

  return useMemo(
    () => ({
      handleEdgeStyleChange,
      handleEdgeLabelChange,
      handleEdgeStartLabelChange,
      handleEdgeEndLabelChange,
      handleEdgeLabelBoldChange,
      handleEdgeLabelFontSizeChange,
      handleNodeTitleChange,
      handleNodeDisabledChange,
      handleNodesDisabledChange,
      handleIncomeHandleSideChange,
      handleOutcomeHandleSideChange,
      handleAlignNodes,
      handleAutoLayout,
      isAutoLayoutRunning,
    }),
    [
      handleEdgeStyleChange,
      handleEdgeLabelChange,
      handleEdgeStartLabelChange,
      handleEdgeEndLabelChange,
      handleEdgeLabelBoldChange,
      handleEdgeLabelFontSizeChange,
      handleNodeTitleChange,
      handleNodeDisabledChange,
      handleNodesDisabledChange,
      handleIncomeHandleSideChange,
      handleOutcomeHandleSideChange,
      handleAlignNodes,
      handleAutoLayout,
      isAutoLayoutRunning,
    ],
  );
}

export type UseCanvasLayoutResult = ReturnType<typeof useCanvasLayout>;
