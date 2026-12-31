"use client";

import { ChevronsRight, PanelRightOpen } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useResizableWidth } from "@/hooks/use-resizable-width";

import { useTopologyMapStore } from "../stores/topology-map-store";

const RESIZE = {
  storageKey: "manus.topology-map.panel-width",
  defaultWidth: 384,
  minWidth: 300,
  maxWidth: 720,
  handleEdge: "left",
} as const;

/** The right panel: drag its left edge to resize it, or fold it away. */
export function SidePanel({ children }: { children: ReactNode }) {
  const collapsed = useTopologyMapStore((state) => state.panelCollapsed);
  const setCollapsed = useTopologyMapStore((state) => state.setPanelCollapsed);
  const { width, separatorProps, reset } = useResizableWidth(RESIZE);

  if (collapsed) {
    return (
      <aside className="flex w-11 shrink-0 flex-col items-center rounded-md border bg-card pt-2">
        <Button
          aria-label="Expand panel"
          onClick={() => setCollapsed(false)}
          size="icon"
          variant="ghost"
        >
          <PanelRightOpen className="size-4" />
        </Button>
      </aside>
    );
  }

  return (
    <aside
      className="relative flex min-h-0 shrink-0 flex-col rounded-md border bg-card"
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
      <div className="flex justify-end px-1 pt-1">
        <Button
          aria-label="Collapse panel"
          onClick={() => setCollapsed(true)}
          size="icon"
          variant="ghost"
        >
          <ChevronsRight className="size-4" />
        </Button>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-auto px-3 pb-3">
        {children}
      </div>
    </aside>
  );
}
