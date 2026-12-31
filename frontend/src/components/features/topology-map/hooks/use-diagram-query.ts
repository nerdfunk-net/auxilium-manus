"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Diagram, DiagramRequest } from "../types/topology-map";

/** The graph of what is on the map now: one device once, one link per cable. */
export function useDiagramQuery() {
  const { apiCall } = useApi();
  const devices = useTopologyMapStore((state) => state.devices);
  const manualLinks = useTopologyMapStore((state) => state.manualLinks);
  const hideNeighbors = useTopologyMapStore(
    (state) => state.view.hideNeighbors,
  );

  const request = useMemo<DiagramRequest>(
    () => ({
      devices: devices.map(({ name, ip, links }) => ({ name, ip, links })),
      manual_links: manualLinks.map((l) => ({
        a: l.a,
        a_port: l.aPort,
        b: l.b,
        b_port: l.bPort,
      })),
      hide_neighbors: hideNeighbors,
    }),
    [devices, manualLinks, hideNeighbors],
  );

  const query = useQuery({
    queryKey: queryKeys.topologyMap.diagram(request),
    queryFn: () =>
      apiCall<Diagram>("topology-map/diagram", {
        method: "POST",
        body: JSON.stringify(request),
      }),
    enabled: devices.length > 0,
    // The old drawing stays while the next one is made.
    placeholderData: keepPreviousData,
    staleTime: Infinity,
    retry: false,
  });

  // A refused request has no data of its own: the last drawing stays, beside the error.
  const [last, setLast] = useState<Diagram>();
  const drawn = devices.length > 0 ? (query.data ?? last) : undefined;
  if (drawn !== last) setLast(drawn);

  return { data: drawn, error: query.error };
}
