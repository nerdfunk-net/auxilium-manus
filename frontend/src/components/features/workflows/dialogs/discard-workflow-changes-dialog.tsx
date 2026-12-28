"use client";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import type { useOpenWorkflow } from "../hooks/use-open-workflow";

interface DiscardWorkflowChangesDialogProps {
  navigation: ReturnType<typeof useOpenWorkflow>;
}

export function DiscardWorkflowChangesDialog({ navigation }: DiscardWorkflowChangesDialogProps) {
  const { pendingNav, cancel, confirm } = navigation;

  return (
    <Dialog open={pendingNav != null} onOpenChange={(next) => !next && cancel()}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>Discard unsaved changes?</DialogTitle>
          <DialogDescription>
            The workflow builder has unsaved changes. Loading{" "}
            <span className="font-medium">{pendingNav?.workflowName}</span> will discard them.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={cancel}>
            Cancel
          </Button>
          <Button type="button" variant="destructive" onClick={confirm}>
            Discard &amp; load
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
