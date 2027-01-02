"use client";

import { Ban, CircleCheck, Group, Trash2 } from "lucide-react";

import { AlignButtons } from "@/components/shared/align/align-buttons";
import { Button } from "@/components/ui/button";

import type { EdgeAlignment } from "@/components/shared/align/align-boxes";
import type { ProjectedCanvasNode } from "../types/workflow-canvas";

interface MultiStepLayoutPanelProps {
  nodes: ProjectedCanvasNode[];
  canGroup?: boolean;
  onAlign: (alignment: EdgeAlignment) => void;
  onDelete: () => void;
  onSetDisabled?: (disabled: boolean) => void;
  onGroup?: () => void;
}

export function MultiStepLayoutPanel({
  nodes,
  canGroup = false,
  onAlign,
  onDelete,
  onSetDisabled,
  onGroup,
}: MultiStepLayoutPanelProps) {
  return (
    <div>
      <p className="text-[13px] font-semibold">{nodes.length} steps selected</p>
      <p className="mt-1 text-xs text-muted-foreground">
        Align the selected steps.
      </p>

      <div className="mt-4">
        <AlignButtons onAlign={onAlign} />
      </div>

      {onSetDisabled ? (
        <>
          <p className="mt-4 text-[11px] font-semibold uppercase tracking-[.05em] text-muted-foreground">
            Status
          </p>
          <div className="mt-2.5 grid grid-cols-2 gap-1.5">
            <Button
              className="h-8 gap-1 px-1.5 text-[11px]"
              onClick={() => onSetDisabled(true)}
              size="sm"
              title="Disable selected steps"
              variant="outline"
            >
              <Ban className="size-3 shrink-0" aria-hidden />
              Disable
            </Button>
            <Button
              className="h-8 gap-1 px-1.5 text-[11px]"
              onClick={() => onSetDisabled(false)}
              size="sm"
              title="Enable selected steps"
              variant="outline"
            >
              <CircleCheck className="size-3 shrink-0" aria-hidden />
              Enable
            </Button>
          </div>
        </>
      ) : null}

      {canGroup ? (
        <Button
          className="mt-4 w-full gap-1.5"
          onClick={onGroup}
          size="sm"
          variant="outline"
        >
          <Group className="size-3.5" aria-hidden />
          Group selected steps
        </Button>
      ) : null}

      <Button
        className="mt-2 w-full gap-1.5 border-destructive/30 text-destructive hover:bg-destructive/5 hover:text-destructive"
        onClick={onDelete}
        size="sm"
        variant="outline"
      >
        <Trash2 className="size-3.5" aria-hidden />
        Delete {nodes.length} steps
      </Button>
    </div>
  );
}
