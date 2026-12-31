"use client";

import { useCallback, useState } from "react";

import { SaveAsDialog } from "@/components/shared/saved-items/save-as-dialog";
import type { SaveAsValues } from "@/components/shared/saved-items/types";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { useWorkflowCheckNameMutation } from "@/hooks/queries/use-workflow-check-name";

import { useWorkflowGitRepositories } from "../hooks/use-workflow-git-repositories";
import type { WorkflowVisibility } from "../types/workflow-persistence";

type SaveValues = SaveAsValues & { is_version_controlled: boolean };

interface WorkflowSaveAsDialogProps {
  open: boolean;
  defaultName?: string;
  defaultDescription?: string;
  defaultFolder?: string;
  defaultVisibility?: WorkflowVisibility;
  defaultIsVersionControlled?: boolean;
  isSaving?: boolean;
  onSave: (values: SaveValues) => void;
  onOverwrite: (values: SaveValues, existingId: number) => void;
  onClose: () => void;
}

export function WorkflowSaveAsDialog({
  defaultIsVersionControlled = false,
  onSave,
  onOverwrite,
  ...props
}: WorkflowSaveAsDialogProps) {
  const { mutateAsync: checkName } = useWorkflowCheckNameMutation();
  const { hasConfiguredGitRepository } = useWorkflowGitRepositories();
  // The switch follows the loaded workflow again whenever that one changes.
  const [choice, setChoice] = useState({
    base: defaultIsVersionControlled,
    value: defaultIsVersionControlled,
  });
  if (choice.base !== defaultIsVersionControlled) {
    setChoice({ base: defaultIsVersionControlled, value: defaultIsVersionControlled });
  }
  const versionControlled = choice.value;

  const save = useCallback(
    (values: SaveAsValues) => onSave({ ...values, is_version_controlled: versionControlled }),
    [onSave, versionControlled],
  );
  const overwrite = useCallback(
    (values: SaveAsValues, existingId: number) =>
      onOverwrite({ ...values, is_version_controlled: versionControlled }, existingId),
    [onOverwrite, versionControlled],
  );

  return (
    <SaveAsDialog
      {...props}
      title="Save Workflow As"
      description="Save the current workflow with a new name and location."
      noun="workflow"
      namePlaceholder="My workflow"
      idPrefix="wf"
      checkName={checkName}
      onSave={save}
      onOverwrite={overwrite}
    >
      <div className="flex items-center justify-between rounded-lg border px-3 py-2">
        <div>
          <Label className="mb-0" htmlFor="wf-save-as-version-controlled">
            Version controlled
          </Label>
          <p className="text-xs text-muted-foreground">
            {hasConfiguredGitRepository
              ? "Every save is also committed to the configured Git repository."
              : "Configure a Git repository in Settings → Git Repositories first."}
          </p>
        </div>
        <Switch
          id="wf-save-as-version-controlled"
          checked={versionControlled}
          disabled={!hasConfiguredGitRepository && !versionControlled}
          onCheckedChange={(value) => setChoice((current) => ({ ...current, value }))}
        />
      </div>
    </SaveAsDialog>
  );
}
