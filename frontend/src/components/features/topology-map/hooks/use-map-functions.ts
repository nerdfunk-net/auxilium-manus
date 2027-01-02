"use client";

import { useMemo } from "react";

import { useResolvedFunctionsQuery } from "@/hooks/queries/use-device-functions";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Diagram } from "../types/topology-map";
import { effectiveFunctions } from "../utils/device-functions";

/**
 * The function of every drawn device, by its name: what the user set, else what the rules say
 * (`byRules` is the latter alone).
 */
export function useMapFunctions(diagram: Diagram) {
  const sourceId = useTopologyMapStore((state) => state.sourceId);
  const overrides = useTopologyMapStore((state) => state.deviceFunctions);
  const devices = useMemo(
    () =>
      diagram.nodes.map((node) => ({
        name: node.name,
        inventory_name: node.added
          ? node.name
          : node.in_inventory
            ? (node.inventory_name ?? node.name)
            : null,
      })),
    [diagram],
  );
  const { data, error, isFetching } = useResolvedFunctionsQuery(
    sourceId,
    devices,
  );
  const resolved = useMemo(
    () =>
      data
        ? {
            byRules: data.functions,
            warnings: data.warnings ?? [],
            functions: effectiveFunctions(data.functions, overrides),
          }
        : undefined,
    [data, overrides],
  );
  return { data: resolved, error, isFetching };
}
