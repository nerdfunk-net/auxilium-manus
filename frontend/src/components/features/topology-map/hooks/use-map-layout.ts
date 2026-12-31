"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { queryKeys } from "@/lib/query-keys";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Diagram, Positions } from "../types/topology-map";
import { arrange, keepPlaces } from "../utils/layout";

/** Where every device of the map goes: ELK's arrangement, or the user's once they moved one. */
export function useMapLayout(diagram: Diagram): Positions | null {
  const direction = useTopologyMapStore((state) => state.view.direction);
  const kept = useTopologyMapStore((state) => state.positions);
  const proposed = useQuery({
    queryKey: queryKeys.topologyMap.layout({ diagram, direction }),
    queryFn: () => arrange(diagram, direction),
    placeholderData: (previous) => previous,
    staleTime: Infinity,
    retry: false,
  });

  return useMemo(() => {
    if (!proposed.data) return null;
    // Also fills the places a previous answer, still shown while ELK works, does not have.
    return keepPlaces(
      kept ?? (proposed.isPlaceholderData ? {} : proposed.data),
      diagram,
      proposed.data,
    );
  }, [diagram, kept, proposed.data, proposed.isPlaceholderData]);
}
