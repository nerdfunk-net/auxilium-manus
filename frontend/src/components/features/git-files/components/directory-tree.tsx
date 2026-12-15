"use client";

import { ChevronDown, ChevronRight, Folder, FolderOpen } from "lucide-react";
import { useCallback, useState } from "react";

import { cn } from "@/lib/utils";

import type { GitTreeNode } from "../types/git-files";

interface DirectoryTreeProps {
  root: GitTreeNode;
  /** Path of the selected directory; "" is the repository root. */
  selectedPath: string;
  onSelect: (path: string) => void;
}

interface NodeProps {
  node: GitTreeNode;
  depth: number;
  expanded: ReadonlySet<string>;
  selectedPath: string;
  onToggle: (path: string) => void;
  onSelect: (path: string) => void;
}

function TreeNode({ node, depth, expanded, selectedPath, onToggle, onSelect }: NodeProps) {
  const isOpen = expanded.has(node.path);
  const hasChildren = node.children.length > 0;
  const Chevron = isOpen ? ChevronDown : ChevronRight;
  const FolderIcon = isOpen ? FolderOpen : Folder;

  return (
    <li>
      <div
        className={cn(
          "flex items-center gap-1 rounded-md py-1 pr-2 text-sm hover:bg-muted",
          selectedPath === node.path && "bg-muted font-medium",
        )}
        style={{ paddingLeft: depth * 12 + 4 }}
      >
        <button
          type="button"
          aria-label={isOpen ? `Collapse ${node.name || "root"}` : `Expand ${node.name || "root"}`}
          className={cn("size-5 shrink-0 text-muted-foreground", !hasChildren && "invisible")}
          onClick={() => onToggle(node.path)}
        >
          <Chevron className="size-4" />
        </button>
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
          onClick={() => onSelect(node.path)}
          aria-current={selectedPath === node.path ? "true" : undefined}
        >
          <FolderIcon className="size-4 shrink-0 text-muted-foreground" />
          <span className="truncate">{node.name || "/"}</span>
        </button>
      </div>
      {isOpen && hasChildren ? (
        <ul>
          {node.children.map((child) => (
            <TreeNode
              key={child.path}
              node={child}
              depth={depth + 1}
              expanded={expanded}
              selectedPath={selectedPath}
              onToggle={onToggle}
              onSelect={onSelect}
            />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

const ROOT_OPEN: ReadonlySet<string> = new Set([""]);

export function DirectoryTree({ root, selectedPath, onSelect }: DirectoryTreeProps) {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(ROOT_OPEN);

  const handleToggle = useCallback((path: string) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  }, []);

  return (
    <nav aria-label="Repository directories">
      <ul>
        <TreeNode
          node={root}
          depth={0}
          expanded={expanded}
          selectedPath={selectedPath}
          onToggle={handleToggle}
          onSelect={onSelect}
        />
      </ul>
    </nav>
  );
}
