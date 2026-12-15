"use client";

import { useCallback, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { WorkflowGitDiffViewer } from "@/components/features/workflows/components/workflow-git-diff-viewer";
import { useGitFileContentQuery } from "@/hooks/queries/use-git-files-queries";

import type { GitFileSelection } from "../types/git-files";
import { monacoLanguageFor, selectionLabel } from "../utils/git-files-utils";

interface FileCompareDialogProps {
  repoId: number;
  left: GitFileSelection | null;
  right: GitFileSelection | null;
  onClose: () => void;
}

type DiffLayout = "side-by-side" | "unified";

/** Diff of two files of one repository (the older/left one is the original). */
export function FileCompareDialog({ repoId, left, right, onClose }: FileCompareDialogProps) {
  const [layout, setLayout] = useState<DiffLayout>("side-by-side");
  const [changesOnly, setChangesOnly] = useState(false);
  const [closing, setClosing] = useState(false);
  const leftQuery = useGitFileContentQuery(repoId, left?.path ?? null, left?.ref ?? null);
  const rightQuery = useGitFileContentQuery(repoId, right?.path ?? null, right?.ref ?? null);
  const open = left !== null && right !== null;

  // Unmount Monaco's DiffEditor in its own commit before the Dialog portal goes away
  // (same race as workflow-history-dialog.tsx: "TextModel got disposed ...").
  const handleOpenChange = useCallback(
    (next: boolean) => {
      if (next) return;
      setClosing(true);
      setTimeout(() => {
        setClosing(false);
        onClose();
      }, 0);
    },
    [onClose],
  );

  const error = leftQuery.error ?? rightQuery.error;
  const ready = leftQuery.data && rightQuery.data;

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="flex h-[85vh] max-h-[85vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-6xl">
        <DialogHeader className="border-b px-6 py-4">
          <DialogTitle>Compare files</DialogTitle>
          <DialogDescription className="font-mono text-xs">
            {left ? selectionLabel(left) : ""} → {right ? selectionLabel(right) : ""}
          </DialogDescription>
          <div className="flex flex-wrap items-center gap-4 pt-2">
            <div className="flex gap-1" role="group" aria-label="Diff layout">
              <Button
                size="sm"
                variant={layout === "side-by-side" ? "default" : "outline"}
                onClick={() => setLayout("side-by-side")}
              >
                Side by side
              </Button>
              <Button
                size="sm"
                variant={layout === "unified" ? "default" : "outline"}
                onClick={() => setLayout("unified")}
              >
                Unified
              </Button>
            </div>
            <div className="flex items-center gap-2">
              <Switch
                id="git-diff-changes-only"
                checked={changesOnly}
                onCheckedChange={setChangesOnly}
              />
              <Label htmlFor="git-diff-changes-only">Changes only</Label>
            </div>
          </div>
        </DialogHeader>
        <div className="min-h-0 flex-1">
          {error ? (
            <p className="p-6 text-sm text-destructive">{error.message}</p>
          ) : !ready ? (
            <p className="p-6 text-sm text-muted-foreground">Loading…</p>
          ) : closing || !open ? null : (
            <WorkflowGitDiffViewer
              original={leftQuery.data.content}
              modified={rightQuery.data.content}
              language={monacoLanguageFor(right.path)}
              sideBySide={layout === "side-by-side"}
              hideUnchanged={changesOnly}
            />
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
