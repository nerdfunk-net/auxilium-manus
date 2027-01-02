"use client";

import { GridToggles } from "@/components/shared/canvas-grid";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Diagram } from "../types/topology-map";
import { MapActions } from "./map-actions";

const counted = (count: number, word: string) =>
  `${count} ${word}${count === 1 ? "" : "s"}`;

/** What is drawn, and how dragging behaves. */
export function StatusBar({ diagram }: { diagram?: Diagram }) {
  const hasDevices = useTopologyMapStore((state) => state.devices.length > 0);
  const showGrid = useTopologyMapStore((state) => state.showGrid);
  const setShowGrid = useTopologyMapStore((state) => state.setShowGrid);
  const snapToGrid = useTopologyMapStore((state) => state.snapToGrid);
  const setSnapToGrid = useTopologyMapStore((state) => state.setSnapToGrid);

  return (
    <footer className="flex h-12 shrink-0 items-center justify-between border-t bg-card px-5 text-xs text-muted-foreground">
      <span>
        {diagram
          ? `${counted(diagram.nodes.length, "device")}, ${counted(diagram.links.length, "link")}`
          : "No devices"}
      </span>
      <span className="flex items-center gap-1.5">
        {diagram && hasDevices ? <MapActions diagram={diagram} /> : null}
        <GridToggles
          showGrid={showGrid}
          onShowGridChange={setShowGrid}
          snapToGrid={snapToGrid}
          onSnapToGridChange={setSnapToGrid}
        />
      </span>
    </footer>
  );
}
