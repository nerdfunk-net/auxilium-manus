"use client";

import { FileText } from "lucide-react";
import { type ReactNode, useCallback, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

import { FolderSidebar } from "./folder-sidebar";
import {
  buildFolderCounts,
  getFolderLabel,
  getSortedFolders,
  normalizeFolder,
} from "./folders";
import type { SavedItem } from "./types";

interface OpenDialogProps<T extends SavedItem> {
  open: boolean;
  title: string;
  description: string;
  /** Plural, as in "Workflows in Root". */
  noun: string;
  items: T[];
  isLoading: boolean;
  hasError: boolean;
  onOpen: (item: T) => void;
  onClose: () => void;
  /** Choosing a row leaves the dialog open (managing instead of opening). */
  keepOpen?: boolean;
  /** Buttons beside a row (rename, delete). */
  renderActions?: (item: T) => ReactNode;
}

export function OpenDialog<T extends SavedItem>({
  open,
  title,
  description,
  noun,
  items,
  isLoading,
  hasError,
  onOpen,
  onClose,
  keepOpen = false,
  renderActions,
}: OpenDialogProps<T>) {
  const folderCounts = useMemo(() => buildFolderCounts(items), [items]);
  const sortedFolders = useMemo(() => getSortedFolders(folderCounts), [folderCounts]);

  const [selectedFolder, setSelectedFolder] = useState<string | null>(null);

  const filtered = useMemo(
    () =>
      selectedFolder === null
        ? items
        : items.filter((item) => normalizeFolder(item.folder) === selectedFolder),
    [items, selectedFolder],
  );

  const handleSelect = useCallback(
    (item: T) => {
      onOpen(item);
      if (!keepOpen) onClose();
    },
    [onOpen, onClose, keepOpen],
  );

  const selectedFolderLabel =
    selectedFolder === null ? "ALL" : getFolderLabel(selectedFolder).toUpperCase();
  const lowerNoun = noun.toLowerCase();

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="flex h-[80vh] max-h-[80vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl">
        <DialogHeader className="border-b px-6 py-4">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>

        <div className="flex min-h-0 flex-1 overflow-hidden">
          <FolderSidebar
            totalCount={items.length}
            folderCounts={folderCounts}
            sortedFolders={sortedFolders}
            selectedFolder={selectedFolder}
            onSelectFolder={setSelectedFolder}
          />

          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <div className="flex-1 overflow-y-auto p-4">
              <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {noun} in <span className="text-primary">{selectedFolderLabel}</span>
              </p>

              {isLoading ? (
                <p className="text-sm text-muted-foreground">Loading…</p>
              ) : hasError ? (
                <p className="text-sm text-destructive">Failed to load {lowerNoun}.</p>
              ) : filtered.length === 0 ? (
                <p className="text-sm italic text-muted-foreground">
                  No {lowerNoun} in this folder.
                </p>
              ) : (
                <div className="space-y-2">
                  {filtered.map((item) => (
                    <div key={item.id} className="flex items-center gap-2">
                      <SelectRow item={item} onSelect={handleSelect} />
                      {renderActions?.(item)}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="flex justify-end border-t px-6 py-4">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function SelectRow<T extends SavedItem>({
  item,
  onSelect,
}: {
  item: T;
  onSelect: (item: T) => void;
}) {
  return (
    <button
      type="button"
      className={cn(
        "flex min-w-0 flex-1 items-center rounded-lg border p-4 text-left transition-colors",
        "hover:border-primary/30 hover:bg-primary/5",
      )}
      onClick={() => onSelect(item)}
    >
      <FileText className="mr-3 size-5 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">{item.name}</span>
          <span className="rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
            {getFolderLabel(item.folder)}
          </span>
        </div>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {item.creator_username ?? "—"} · {new Date(item.updated_at).toLocaleDateString()}
        </p>
      </div>
    </button>
  );
}
