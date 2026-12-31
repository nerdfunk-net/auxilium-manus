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

interface ConflictDialogProps {
  open: boolean;
  title: string;
  description: string;
  saveAsNewLabel: string;
  onOpenChange: (open: boolean) => void;
  onReload: () => void;
  onSaveAsNew: () => void;
  onOverwrite: () => void;
}

/** Shown when a save is refused with 409: a newer version was saved meanwhile. */
export function ConflictDialog({
  open,
  title,
  description,
  saveAsNewLabel,
  onOpenChange,
  onReload,
  onSaveAsNew,
  onOverwrite,
}: ConflictDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {/* The actions wrap: a non-wrapping row is wider than the card and pushes buttons out of it. */}
        <DialogFooter className="gap-2 sm:flex-wrap sm:justify-between">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Keep editing
          </Button>
          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
            <Button variant="outline" onClick={onSaveAsNew}>
              {saveAsNewLabel}
            </Button>
            <Button variant="outline" onClick={onReload}>
              Reload (discard my edits)
            </Button>
            <Button variant="destructive" onClick={onOverwrite}>
              Overwrite
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
