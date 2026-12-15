"use client";

import { Download, Eye, History } from "lucide-react";
import { useMemo } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ColumnResizeHandle } from "@/components/ui/column-resize-handle";
import { formatBytes } from "@/lib/file-utils";
import { useResizableColumns, type ResizableColumn } from "@/hooks/use-resizable-columns";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

import type { GitFileEntry } from "../types/git-files";
import { isInteractiveTarget } from "../utils/git-files-utils";

interface FileTableProps {
  files: readonly GitFileEntry[];
  isSelected: (file: GitFileEntry) => boolean;
  /** False once two files are selected: the remaining checkboxes are disabled. */
  canSelectMore: boolean;
  /** Show the full path instead of the file name (glob search results). */
  showPath?: boolean;
  onToggle: (file: GitFileEntry) => void;
  onView: (file: GitFileEntry) => void;
  onHistory: (file: GitFileEntry) => void;
  onDownload: (file: GitFileEntry) => void;
}

// Module-level so the array identity is stable for the hook's callbacks.
const COLUMNS: readonly (ResizableColumn & { label: string })[] = [
  { key: "name", label: "Filename", defaultWidth: 240, minWidth: 100 },
  { key: "size", label: "Size", defaultWidth: 90, minWidth: 60 },
  { key: "commit", label: "Last commit", defaultWidth: 320, minWidth: 120 },
  { key: "date", label: "Date", defaultWidth: 170, minWidth: 100 },
];
const SELECT_WIDTH = 64;
const ACTIONS_WIDTH = 128;

function formatDate(value: string): string {
  return value ? new Date(value).toLocaleString() : "";
}

export function FileTable({
  files,
  isSelected,
  canSelectMore,
  showPath = false,
  onToggle,
  onView,
  onHistory,
  onDownload,
}: FileTableProps) {
  const { widths, resizeBy, commit, reset } = useResizableColumns("git-files-table", COLUMNS);
  const tableWidth = useMemo(
    () => COLUMNS.reduce((sum, c) => sum + widths[c.key], SELECT_WIDTH + ACTIONS_WIDTH),
    [widths],
  );

  if (files.length === 0) {
    return <p className="p-6 text-sm text-muted-foreground">No files.</p>;
  }
  return (
    <Table style={{ width: tableWidth, tableLayout: "fixed" }} className="max-w-none">
      <colgroup>
        <col style={{ width: SELECT_WIDTH }} />
        {COLUMNS.map((column) => (
          <col key={column.key} style={{ width: widths[column.key] }} />
        ))}
        <col style={{ width: ACTIONS_WIDTH }} />
      </colgroup>
      <TableHeader>
        <TableRow>
          <TableHead>Select</TableHead>
          {COLUMNS.map((column) => (
            <TableHead
              key={column.key}
              className={`relative ${column.key === "size" ? "text-right" : ""}`}
            >
              {column.label}
              <ColumnResizeHandle
                label={column.label}
                width={widths[column.key]}
                onCommit={commit}
                onReset={reset}
                onResize={(delta, startWidth) => resizeBy(column.key, delta, startWidth)}
              />
            </TableHead>
          ))}
          <TableHead className="text-right">Actions</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {files.map((file) => {
          const selected = isSelected(file);
          return (
            <TableRow
              key={file.path}
              data-state={selected ? "selected" : undefined}
              className="cursor-pointer"
              onClick={(event) => {
                if (isInteractiveTarget(event.target)) return;
                if (!selected && !canSelectMore) return;
                onToggle(file);
              }}
            >
              <TableCell>
                <Checkbox
                  aria-label={`Select ${file.path}`}
                  checked={selected}
                  disabled={!selected && !canSelectMore}
                  onCheckedChange={() => onToggle(file)}
                />
              </TableCell>
              <TableCell className="truncate font-mono text-sm" title={file.path}>
                {showPath ? file.path : file.name}
              </TableCell>
              <TableCell className="text-right text-sm tabular-nums">
                {formatBytes(file.size)}
              </TableCell>
              <TableCell className="truncate text-sm">
                {file.last_commit.hash ? (
                  <span className="flex min-w-0 items-baseline gap-2">
                    <code className="text-xs text-muted-foreground">
                      {file.last_commit.short_hash}
                    </code>
                    <span className="min-w-0 truncate" title={file.last_commit.message}>
                      {file.last_commit.message}
                    </span>
                  </span>
                ) : (
                  <span className="text-muted-foreground">Not committed</span>
                )}
              </TableCell>
              <TableCell className="truncate text-sm">
                {formatDate(file.last_commit.date)}
              </TableCell>
              <TableCell className="text-right">
                <div className="flex justify-end gap-1">
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`View ${file.path}`}
                    title="View file content"
                    onClick={() => onView(file)}
                  >
                    <Eye className="size-4" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`History of ${file.path}`}
                    title="View file history"
                    onClick={() => onHistory(file)}
                  >
                    <History className="size-4" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Download ${file.path}`}
                    title="Download file"
                    onClick={() => onDownload(file)}
                  >
                    <Download className="size-4" />
                  </Button>
                </div>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
