"use client";

import { AddItemButton } from "@/components/shared/add-item-button";

import { useWorkflowBuilderStore } from "../hooks/use-workflow-builder-store";
import { ADD_STEP_BUTTON_DRAG_MIME_TYPE } from "../utils/step-catalog";

interface AddStepButtonProps {
  /** Icon-only variant for the collapsed properties panel. */
  compact?: boolean;
}

/**
 * Opens the Steps library. Dragging it onto the canvas stores the drop point
 * (see WorkflowCanvas handleDrop); a plain click opens the library without one.
 */
export function AddStepButton({ compact = false }: AddStepButtonProps) {
  const openStepLibrary = useWorkflowBuilderStore((state) => state.openStepLibrary);

  return (
    <AddItemButton
      compact={compact}
      label="Add new Step"
      mimeType={ADD_STEP_BUTTON_DRAG_MIME_TYPE}
      onClick={() => openStepLibrary(null)}
    />
  );
}
