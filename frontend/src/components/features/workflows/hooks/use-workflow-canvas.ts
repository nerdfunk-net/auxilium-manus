"use client";

import { useMemo } from "react";

import { useCanvasGroups } from "./use-canvas-groups";
import { useCanvasLayout } from "./use-canvas-layout";
import { useCanvasSteps } from "./use-canvas-steps";
import type { LayoutHistory } from "./use-layout-history";
import { useWorkflowCanvasCore } from "./use-workflow-canvas-core";

export type { LoadedCanvasState } from "./use-workflow-canvas-core";

/**
 * Public facade over the canvas hooks — see doc/FEATURE-GROUPING.md "Canvas
 * state architecture". Split into use-workflow-canvas-core.ts (state +
 * React Flow change handlers), use-canvas-layout.ts (edge/node styling,
 * alignment, auto-layout), use-canvas-groups.ts (group/ungroup/rename/open),
 * and use-canvas-steps.ts (add/delete/duplicate steps, node config, static
 * attributes) because one hook owning all of it made the file unreadable at
 * 900+ lines and 30+ callbacks. This file exists so no call site has to know
 * about that split — the returned field set is unchanged.
 */
const ignore = () => {};

/** Undoing under a running auto layout would be overwritten by its result. */
function blockUndo(history: LayoutHistory): LayoutHistory {
  return { ...history, undo: ignore, redo: ignore, canUndo: false, canRedo: false };
}

export function useWorkflowCanvas() {
  const core = useWorkflowCanvasCore();
  const layout = useCanvasLayout(core);
  const groups = useCanvasGroups(core);
  const steps = useCanvasSteps(core, groups);

  return useMemo(
    () => ({
      allNodes: core.allNodes,
      allEdges: core.allEdges,
      groups: core.groups,
      staticAttributes: core.staticAttributes,
      projected: core.projected,
      initialCanvasDraft: core.initialCanvasDraft,
      mountWorkflowId: core.mountWorkflowId,
      activeGroupId: core.activeGroupId,
      applyLoadedCanvas: core.applyLoadedCanvas,
      clearCanvas: core.clearCanvas,
      setAllNodes: core.setAllNodes,
      setGroups: core.setGroups,
      setStaticAttributes: core.setStaticAttributes,
      handleViewportChange: core.handleViewportChange,
      layoutHistory: layout.isAutoLayoutRunning
        ? blockUndo(core.layoutHistory)
        : core.layoutHistory,
      handleNodesChange: core.handleNodesChange,
      handleEdgesChange: core.handleEdgesChange,
      handleConnect: core.handleConnect,
      outcomeProvides: core.flatProvides,
      getGroupConnectionEnds: core.getGroupConnectionEnds,
      pendingGroupConnection: core.pendingGroupConnection,
      resolvePendingGroupConnection: core.resolvePendingGroupConnection,
      handleEdgeStyleChange: layout.handleEdgeStyleChange,
      handleEdgeLabelChange: layout.handleEdgeLabelChange,
      handleEdgeStartLabelChange: layout.handleEdgeStartLabelChange,
      handleEdgeEndLabelChange: layout.handleEdgeEndLabelChange,
      handleEdgeLabelBoldChange: layout.handleEdgeLabelBoldChange,
      handleEdgeLabelFontSizeChange: layout.handleEdgeLabelFontSizeChange,
      handleNodeTitleChange: layout.handleNodeTitleChange,
      handleNodeDisabledChange: layout.handleNodeDisabledChange,
      handleNodesDisabledChange: layout.handleNodesDisabledChange,
      handleIncomeHandleSideChange: layout.handleIncomeHandleSideChange,
      handleOutcomeHandleSideChange: layout.handleOutcomeHandleSideChange,
      handleAlignNodes: layout.handleAlignNodes,
      handleAutoLayout: layout.handleAutoLayout,
      isAutoLayoutRunning: layout.isAutoLayoutRunning,
      handleNodeConfigChange: steps.handleNodeConfigChange,
      handleAddStep: steps.handleAddStep,
      handleAddStepAtPosition: steps.handleAddStepAtPosition,
      handleDeleteNodes: steps.handleDeleteNodes,
      handleDeleteEdge: steps.handleDeleteEdge,
      handleDuplicateNode: steps.handleDuplicateNode,
      handleGroupSelectedSteps: groups.handleGroupSelectedSteps,
      handleMoveToGroup: groups.handleMoveToGroup,
      handleMoveOutOfGroup: groups.handleMoveOutOfGroup,
      handleRenameGroup: groups.handleRenameGroup,
      handleUngroupGroup: groups.handleUngroupGroup,
      handleOpenGroup: groups.handleOpenGroup,
      handleStaticAttributesChange: steps.handleStaticAttributesChange,
    }),
    [core, layout, groups, steps],
  );
}

export type UseWorkflowCanvasResult = ReturnType<typeof useWorkflowCanvas>;
