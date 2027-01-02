"use client";

import {
  MoveToGroupControl,
  type MoveTargetGroup,
} from "./move-to-group-control";
import { MultiStepLayoutPanel } from "./multi-step-layout-panel";
import { groupIdFromNodeId } from "../utils/canvas-group-projection";
import type { EdgeAlignment } from "@/components/shared/align/align-boxes";
import type { ProjectedCanvasNode } from "../types/workflow-canvas";

interface MultiSelectPanelProps {
  nodes: ProjectedCanvasNode[];
  isInsideGroup?: boolean;
  groups: MoveTargetGroup[];
  onMoveToGroup?: (nodeIds: string[], groupId: string) => void;
  onMoveOutOfGroup?: (nodeIds: string[]) => void;
  onAlignNodes?: (nodeIds: string[], alignment: EdgeAlignment) => void;
  onDeleteNodes?: (nodeIds: string[]) => void;
  onNodesDisabledChange?: (nodeIds: string[], disabled: boolean) => void;
  onGroupSelectedSteps?: (nodeIds: string[]) => void;
}

export function MultiSelectPanel({
  nodes,
  isInsideGroup = false,
  groups,
  onMoveToGroup,
  onMoveOutOfGroup,
  onAlignNodes,
  onDeleteNodes,
  onNodesDisabledChange,
  onGroupSelectedSteps,
}: MultiSelectPanelProps) {
  const nodeIds = nodes.map((node) => node.id);
  const canMove = nodes.every(
    (node) =>
      groupIdFromNodeId(node.id) === null && node.data.kind !== "background",
  );

  return (
    <>
      <MultiStepLayoutPanel
        nodes={nodes}
        canGroup={
          !isInsideGroup &&
          nodes.every((node) => groupIdFromNodeId(node.id) === null)
        }
        onAlign={(alignment) => onAlignNodes?.(nodeIds, alignment)}
        onDelete={() => onDeleteNodes?.(nodeIds)}
        onSetDisabled={(disabled) => onNodesDisabledChange?.(nodeIds, disabled)}
        onGroup={() => onGroupSelectedSteps?.(nodeIds)}
      />
      {canMove ? (
        <MoveToGroupControl
          nodeIds={nodeIds}
          groups={groups}
          isInsideGroup={isInsideGroup}
          onMoveToGroup={onMoveToGroup}
          onMoveOutOfGroup={onMoveOutOfGroup}
        />
      ) : null}
    </>
  );
}
