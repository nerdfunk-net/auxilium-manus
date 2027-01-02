"use client";

import { GridToggles } from "@/components/shared/canvas-grid";

import { useTopologyMapStore } from "../stores/topology-map-store";
import { type Diagram, NO_DEVICES } from "../types/topology-map";
import { MapActions } from "./map-actions";

const counted = (count: number, word: string) =>
  `${count} ${word}${count === 1 ? "" : "s"}`;

/** What is drawn, and how dragging behaves. */
export function StatusBar({ diagram }: { diagram?: Diagram }) {
  const hasDevices = useTopologyMapStore((state) => state.devices.length > 0);
  const hasItems = useTopologyMapStore((state) => state.annotations.length > 0);
  // With devices, once they are drawn; a map of items only has nothing to wait for.
  const shown = hasDevices ? diagram : hasItems ? NO_DEVICES : undefined;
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
        {shown ? <MapActions diagram={shown} /> : null}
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
