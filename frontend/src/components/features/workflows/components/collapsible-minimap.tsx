"use client";

import { CollapsibleMiniMap } from "@/components/shared/collapsible-minimap";

import { useWorkflowBuilderStore } from "../hooks/use-workflow-builder-store";

/** The shared overview, remembering in the builder store whether it is open. */
export function WorkflowMiniMap() {
  const open = useWorkflowBuilderStore((state) => state.overviewPanelOpen);
  const setOpen = useWorkflowBuilderStore((state) => state.setOverviewPanelOpen);

  return <CollapsibleMiniMap open={open} onOpenChange={setOpen} />;
}
