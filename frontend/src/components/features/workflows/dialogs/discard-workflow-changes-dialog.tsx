"use client";

import { DiscardDialog } from "@/components/shared/saved-items/discard-dialog";

import type { useOpenWorkflow } from "../hooks/use-open-workflow";

interface DiscardWorkflowChangesDialogProps {
  navigation: ReturnType<typeof useOpenWorkflow>;
}

export function DiscardWorkflowChangesDialog({ navigation }: DiscardWorkflowChangesDialogProps) {
  const { pendingNav, cancel, confirm } = navigation;

  return (
    <DiscardDialog
      open={pendingNav != null}
      confirmLabel="Discard & load"
      onCancel={cancel}
      onConfirm={confirm}
    >
      The workflow builder has unsaved changes. Loading{" "}
      <span className="font-medium">{pendingNav?.workflowName}</span> will discard them.
    </DiscardDialog>
  );
}
