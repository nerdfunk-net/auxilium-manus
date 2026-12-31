"use client";

import { ChevronDown, FilePlus, FolderCog, FolderOpen, Save, SaveAll } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

interface FileMenuProps {
  onNew: () => void;
  onOpen: () => void;
  /** Left out where the user may change nothing. */
  onManage?: () => void;
  onSave?: () => void;
  onSaveAs?: () => void;
  saveDisabled?: boolean;
  /** More entries of one editor, after a separator. */
  children?: ReactNode;
}

function Shortcut({ keys }: { keys: string }) {
  return <span className="ml-auto text-xs tracking-widest text-muted-foreground">{keys}</span>;
}

/** The "File" menu of the editors (workflows, topology maps). */
export function FileMenu({
  onNew,
  onOpen,
  onManage,
  onSave,
  onSaveAs,
  saveDisabled = false,
  children,
}: FileMenuProps) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline">
          File
          <ChevronDown className="size-4" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={onNew}>
          <FilePlus className="size-4" />
          New
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={onOpen}>
          <FolderOpen className="size-4" />
          Open…
          <Shortcut keys="Ctrl+O" />
        </DropdownMenuItem>
        {onManage ? (
          <DropdownMenuItem onSelect={onManage}>
            <FolderCog className="size-4" />
            Manage…
          </DropdownMenuItem>
        ) : null}
        {onSave || onSaveAs ? <DropdownMenuSeparator /> : null}
        {onSave ? (
          <DropdownMenuItem onSelect={onSave} disabled={saveDisabled}>
            <Save className="size-4" />
            Save
            <Shortcut keys="Ctrl+S" />
          </DropdownMenuItem>
        ) : null}
        {onSaveAs ? (
          <DropdownMenuItem onSelect={onSaveAs} disabled={saveDisabled}>
            <SaveAll className="size-4" />
            Save As…
            <Shortcut keys="Ctrl+Shift+S" />
          </DropdownMenuItem>
        ) : null}
        {children ? (
          <>
            <DropdownMenuSeparator />
            {children}
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
