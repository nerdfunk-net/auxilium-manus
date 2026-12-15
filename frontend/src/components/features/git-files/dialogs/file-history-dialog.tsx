"use client";

import { Download, Eye } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useGitFileHistoryQuery } from "@/hooks/queries/use-git-files-queries";

import type { GitFileSelection, GitHistoryEntry } from "../types/git-files";
import { isInteractiveTarget, selectionKey } from "../utils/git-files-utils";

interface FileHistoryDialogProps {
  repoId: number;
  /** Path whose history is shown; null closes the dialog. */
  path: string | null;
  selection: readonly GitFileSelection[];
  canSelectMore: boolean;
  onToggle: (item: GitFileSelection) => void;
  onView: (item: GitFileSelection) => void;
  onDownload: (item: GitFileSelection) => void;
  onCompare: () => void;
  onClose: () => void;
}

const TYPE_LABEL: Record<GitHistoryEntry["type"], string> = {
  new: "New",
  edit: "Edit",
  deleted: "Deleted",
};

function asSelection(path: string, commit: GitHistoryEntry): GitFileSelection {
  return { path, ref: commit.hash, shortRef: commit.short_hash, date: commit.date };
}

export function FileHistoryDialog({
  repoId,
  path,
  selection,
  canSelectMore,
  onToggle,
  onView,
  onDownload,
  onCompare,
  onClose,
}: FileHistoryDialogProps) {
  const { data, isLoading, error } = useGitFileHistoryQuery(repoId, path);
  const selectedKeys = new Set(selection.map(selectionKey));

  return (
    <Dialog open={path !== null} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent className="flex max-h-[85vh] flex-col gap-3 sm:max-w-5xl">
        <DialogHeader>
          <DialogTitle>History</DialogTitle>
          <DialogDescription className="font-mono text-xs">{path}</DialogDescription>
        </DialogHeader>
        {selection.length === 2 ? (
          <div>
            <Button size="sm" onClick={onCompare}>
              Compare Selected
            </Button>
          </div>
        ) : null}
        <div className="min-h-0 flex-1 overflow-auto">
          {isLoading ? <p className="p-4 text-sm text-muted-foreground">Loading…</p> : null}
          {error ? <p className="p-4 text-sm text-destructive">{error.message}</p> : null}
          {data && path ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-10">Select</TableHead>
                  <TableHead>Commit</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead>Message</TableHead>
                  <TableHead>Author</TableHead>
                  <TableHead>Date</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.commits.map((commit) => {
                  const item = asSelection(path, commit);
                  const selected = selectedKeys.has(selectionKey(item));
                  const gone = commit.type === "deleted";
                  return (
                    <TableRow
                      key={commit.hash}
                      data-state={selected ? "selected" : undefined}
                      className={gone ? undefined : "cursor-pointer"}
                      onClick={(event) => {
                        if (isInteractiveTarget(event.target)) return;
                        if (gone || (!selected && !canSelectMore)) return;
                        onToggle(item);
                      }}
                    >
                      <TableCell>
                        <Checkbox
                          aria-label={`Select ${commit.short_hash}`}
                          checked={selected}
                          disabled={gone || (!selected && !canSelectMore)}
                          onCheckedChange={() => onToggle(item)}
                        />
                      </TableCell>
                      <TableCell>
                        <code className="text-xs">{commit.short_hash}</code>
                      </TableCell>
                      <TableCell>
                        <Badge variant={gone ? "destructive" : "secondary"}>
                          {TYPE_LABEL[commit.type]}
                        </Badge>
                      </TableCell>
                      <TableCell className="max-w-xs truncate" title={commit.message}>
                        {commit.message}
                      </TableCell>
                      <TableCell>{commit.author}</TableCell>
                      <TableCell className="whitespace-nowrap text-sm">
                        {new Date(commit.date).toLocaleString()}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={`View ${commit.short_hash}`}
                          title="View this version"
                          disabled={gone}
                          onClick={() => onView(item)}
                        >
                          <Eye className="size-4" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={`Download ${commit.short_hash}`}
                          title="Download this version"
                          disabled={gone}
                          onClick={() => onDownload(item)}
                        >
                          <Download className="size-4" />
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          ) : null}
          {data?.truncated ? (
            <p className="p-2 text-xs text-muted-foreground">Showing the newest commits only.</p>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}
