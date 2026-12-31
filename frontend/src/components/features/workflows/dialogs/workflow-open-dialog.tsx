"use client";

import { useMemo } from "react";

import { OpenDialog } from "@/components/shared/saved-items/open-dialog";
import { useWorkflowsQuery } from "@/hooks/queries/use-workflows-query";

import type { WorkflowSummary } from "../types/workflow-persistence";

interface WorkflowOpenDialogProps {
  open: boolean;
  onOpen: (workflow: WorkflowSummary) => void;
  onClose: () => void;
}

export function WorkflowOpenDialog({ open, onOpen, onClose }: WorkflowOpenDialogProps) {
  const { data, isLoading, error } = useWorkflowsQuery();
  const workflows = useMemo(() => data?.workflows ?? [], [data]);

  return (
    <OpenDialog
      open={open}
      title="Open Workflow"
      description="Browse and open a saved workflow."
      noun="Workflows"
      items={workflows}
      isLoading={isLoading}
      hasError={Boolean(error)}
      onOpen={onOpen}
      onClose={onClose}
    />
  );
}
