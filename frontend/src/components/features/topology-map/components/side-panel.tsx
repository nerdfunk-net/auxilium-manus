"use client";

import { ChevronsRight, PanelRightOpen } from "lucide-react";
import type { ReactNode } from "react";

import { AddItemButton } from "@/components/shared/add-item-button";
import { Button } from "@/components/ui/button";
import { useResizableWidth } from "@/hooks/use-resizable-width";

import { useTopologyMapStore } from "../stores/topology-map-store";
import { ADD_ITEM_DRAG_MIME_TYPE } from "../utils/item-library";

const RESIZE = {
  storageKey: "manus.topology-map.panel-width",
  defaultWidth: 384,
  minWidth: 300,
  maxWidth: 720,
  handleEdge: "left",
} as const;

interface SidePanelProps {
  onAddItem: () => void;
  /** What is always there, below "Add new Item". */
  deviceForm: ReactNode;
  children: ReactNode;
}

/** The right panel: drag its left edge to resize it, or fold it away. */
export function SidePanel({ onAddItem, deviceForm, children }: SidePanelProps) {
  const collapsed = useTopologyMapStore((state) => state.panelCollapsed);
  const setCollapsed = useTopologyMapStore((state) => state.setPanelCollapsed);
  const { width, separatorProps, reset } = useResizableWidth(RESIZE);

  const addButton = (compact: boolean) => (
    <AddItemButton
      compact={compact}
      label="Add new Item"
      mimeType={ADD_ITEM_DRAG_MIME_TYPE}
      onClick={onAddItem}
    />
  );

  if (collapsed) {
    return (
      <aside className="flex w-11 shrink-0 flex-col items-center border-l bg-card pt-3.5 gap-2">
        <Button
          aria-label="Expand panel"
          onClick={() => setCollapsed(false)}
          size="icon"
          variant="ghost"
        >
          <PanelRightOpen className="size-4" />
        </Button>
        {addButton(true)}
      </aside>
    );
  }

  return (
    <aside
      className="relative flex min-h-0 shrink-0 flex-col border-l bg-card"
      style={{ width }}
    >
      <div
        {...separatorProps}
        aria-label="Resize panel"
        role="separator"
        className="absolute inset-y-0 -left-1 z-10 w-2 cursor-col-resize touch-none select-none transition-colors hover:bg-primary/30 focus-visible:bg-primary/40 focus-visible:outline-none active:bg-primary/40"
        onDoubleClick={reset}
        title="Drag to resize, double-click to reset"
      />
      <div className="shrink-0 border-b px-3.5 pt-3">
        <div className="flex items-center justify-between gap-2">
          {addButton(false)}
          <Button
            aria-label="Collapse panel"
            onClick={() => setCollapsed(true)}
            size="icon"
            variant="ghost"
          >
            <ChevronsRight className="size-4" />
          </Button>
        </div>
        <p className="px-0.5 pb-3 pt-2 text-xs text-muted-foreground">
          Click to browse the item library, or drag onto the map to choose where
          the item goes.
        </p>
        <hr className="-mx-3.5 border-border" />
        <div className="py-3">{deviceForm}</div>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3.5">
        {children}
      </div>
    </aside>
  );
}
