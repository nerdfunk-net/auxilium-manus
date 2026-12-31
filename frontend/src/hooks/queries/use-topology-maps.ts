"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import type {
  TopologyMapCreate,
  TopologyMapDetail,
  TopologyMapSummary,
  TopologyMapUpdate,
} from "@/components/features/topology-map/types/saved-map";
import type { NameCheckResult } from "@/components/shared/saved-items/types";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

const PATH = "topology-map/maps";

export function useTopologyMapsQuery() {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.topologyMap.maps(),
    queryFn: () => apiCall<{ maps: TopologyMapSummary[] }>(PATH),
    // Its `updated_at` is what a rename is checked against.
    staleTime: 0,
  });
}

export function useTopologyMapApi() {
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const onSettled = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.topologyMap.maps() });

  const createMap = useMutation({
    mutationFn: (data: TopologyMapCreate) =>
      apiCall<TopologyMapDetail>(PATH, {
        method: "POST",
        body: JSON.stringify(data),
      }),
    onSettled,
  });
  const updateMap = useMutation({
    mutationFn: ({ id, data }: { id: number; data: TopologyMapUpdate }) =>
      apiCall<TopologyMapDetail>(`${PATH}/${id}`, {
        method: "PUT",
        body: JSON.stringify(data),
      }),
    onSettled,
  });
  const deleteMap = useMutation({
    mutationFn: (id: number) =>
      apiCall<void>(`${PATH}/${id}`, { method: "DELETE" }),
    // Also after a failure: the map may be gone already.
    onSettled,
  });

  const create = createMap.mutateAsync;
  const update = updateMap.mutateAsync;
  const remove = deleteMap.mutateAsync;
  const isSaving = createMap.isPending || updateMap.isPending;

  return useMemo(
    () => ({
      create,
      update,
      remove,
      isSaving,
      load: (id: number) => apiCall<TopologyMapDetail>(`${PATH}/${id}`),
      checkName: (input: {
        name: string;
        folder: string;
        visibility: string;
      }) =>
        apiCall<NameCheckResult>(
          `${PATH}/check-name?${new URLSearchParams(input).toString()}`,
        ),
    }),
    [apiCall, create, update, remove, isSaving],
  );
}
