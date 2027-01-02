"use client";

import { AlignButtons } from "@/components/shared/align/align-buttons";

import { useMapLayout } from "../hooks/use-map-layout";
import { useTopologyMapStore } from "../stores/topology-map-store";
import { type Diagram, sameDevice } from "../types/topology-map";
import { alignDevices } from "../utils/align";
import { nodeKeys } from "../utils/layout";

/** Lines up the selected devices; like a drag, this ends the automatic arrangement. */
export function DeviceAlign({
  diagram,
  names,
}: {
  diagram: Diagram;
  names: string[];
}) {
  const positions = useMapLayout(diagram);
  const setPositions = useTopologyMapStore((state) => state.setPositions);

  return (
    <AlignButtons
      onAlign={(alignment) => {
        if (!positions) return;
        const ids = nodeKeys(diagram);
        const keys = diagram.nodes
          .filter((node) => names.some((name) => sameDevice(name, node.name)))
          .map((node) => ids.get(node.id)!);
        setPositions({
          ...positions,
          ...alignDevices(positions, keys, alignment),
        });
      }}
    />
  );
}
