"use client";

import { AlignButtons } from "@/components/shared/align/align-buttons";

import { drawnSize } from "../hooks/use-annotation-nodes";
import { useMapLayout } from "../hooks/use-map-layout";
import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Annotation } from "../types/annotations";
import { type Diagram, NO_DEVICES, sameDevice } from "../types/topology-map";
import { alignItems } from "../utils/align";
import { nodeKeys } from "../utils/layout";

/** Lines up the selected devices and annotations; moving a device ends the automatic arrangement. */
export function MapAlign({
  diagram = NO_DEVICES,
  names,
  annotations,
}: {
  diagram?: Diagram;
  names: string[];
  annotations: Annotation[];
}) {
  const positions = useMapLayout(diagram);
  const setPositions = useTopologyMapStore((state) => state.setPositions);
  const move = useTopologyMapStore((state) => state.moveAnnotations);

  return (
    <AlignButtons
      onAlign={(alignment) => {
        // Devices that are not placed yet would be left behind.
        if (names.length > 0 && !positions) return;
        const ids = nodeKeys(diagram);
        const keys = diagram.nodes
          .filter((node) => names.some((name) => sameDevice(name, node.name)))
          .map((node) => ids.get(node.id)!);
        const places = alignItems(
          { annotations, positions: positions ?? {}, keys },
          alignment,
          drawnSize,
        );
        if (keys.length > 0) {
          setPositions({ ...positions, ...places.devices });
        }
        move(places.annotations);
      }}
    />
  );
}
