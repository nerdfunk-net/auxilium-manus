"use client";

import { useCallback, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { useWorkflowBuilderStore } from "./use-workflow-builder-store";

export interface PendingWorkflowNav {
  workflowId: number;
  workflowName: string;
  thenRuns: boolean;
}

/**
 * Open a workflow from another page, in the builder or (`thenRuns`) on its runs page.
 * Render `DiscardWorkflowChangesDialog` with the result: it asks before unsaved edits are lost.
 */
export function useOpenWorkflow() {
  const router = useRouter();
  const builderWorkflowId = useWorkflowBuilderStore((state) => state.workflowId);
  const builderIsDirty = useWorkflowBuilderStore((state) => state.isDirty);
  const requestWorkflowLoad = useWorkflowBuilderStore((state) => state.requestWorkflowLoad);
  const [pendingNav, setPendingNav] = useState<PendingWorkflowNav | null>(null);

  const goToBuilder = useCallback(
    (workflowId: number, thenRuns: boolean) => {
      requestWorkflowLoad(workflowId, thenRuns);
      router.push("/workflows");
    },
    [requestWorkflowLoad, router],
  );

  const openWorkflow = useCallback(
    (target: PendingWorkflowNav) => {
      const alreadyLoaded = builderWorkflowId === target.workflowId;
      // Runs of the already-loaded workflow: just switch views. The runs page never
      // touches the canvas, so unsaved edits are safe.
      if (target.thenRuns && alreadyLoaded) {
        router.push("/workflows/runs");
        return;
      }
      if (builderIsDirty) {
        setPendingNav(target);
        return;
      }
      if (alreadyLoaded) {
        router.push("/workflows");
        return;
      }
      goToBuilder(target.workflowId, target.thenRuns);
    },
    [builderWorkflowId, builderIsDirty, goToBuilder, router],
  );

  const cancel = useCallback(() => setPendingNav(null), []);

  const confirm = useCallback(() => {
    if (!pendingNav) return;
    goToBuilder(pendingNav.workflowId, pendingNav.thenRuns);
    setPendingNav(null);
  }, [pendingNav, goToBuilder]);

  return useMemo(
    () => ({ openWorkflow, pendingNav, cancel, confirm }),
    [openWorkflow, pendingNav, cancel, confirm],
  );
}
