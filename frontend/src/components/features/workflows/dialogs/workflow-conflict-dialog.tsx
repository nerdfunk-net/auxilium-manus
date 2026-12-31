"use client";

import { ConflictDialog } from "@/components/shared/saved-items/conflict-dialog";

interface WorkflowConflictDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onReload: () => void;
  onSaveAsNew: () => void;
  onOverwrite: () => void;
}

export function WorkflowConflictDialog(props: WorkflowConflictDialogProps) {
  return (
    <ConflictDialog
      {...props}
      title="This workflow changed"
      description="Someone else (or an AI session) saved a newer version after you opened it. Reload to discard your edits and see the new version, save your canvas as a new workflow, or overwrite the newer version with yours."
      saveAsNewLabel="Save as new workflow"
    />
  );
}
