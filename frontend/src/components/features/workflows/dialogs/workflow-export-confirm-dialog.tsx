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

interface WorkflowExportConfirmDialogProps {
  /** What the file would leave out; empty keeps the dialog closed. */
  problems: string[];
  onConfirm: () => void;
  onCancel: () => void;
}

export function WorkflowExportConfirmDialog({
  problems,
  onConfirm,
  onCancel,
}: WorkflowExportConfirmDialogProps) {
  return (
    <Dialog open={problems.length > 0} onOpenChange={(open) => !open && onCancel()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Export without everything?</DialogTitle>
          <DialogDescription>
            Some linked reports could not be read. Importing this file removes the links to the
            reports it does not contain.
          </DialogDescription>
        </DialogHeader>
        <ul className="list-disc space-y-1 pl-5 text-xs">
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancel
          </Button>
          <Button type="button" onClick={onConfirm}>
            Export anyway
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
