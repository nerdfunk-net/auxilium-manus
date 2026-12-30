"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  ConfigKind,
  ConfigMapData,
  ConfigRepository,
} from "@/components/features/config-map/types/config-map";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

export interface ConfigMapRequest {
  sourceId: string;
  deviceName: string;
  kind: ConfigKind;
  repository: string;
}

export function useConfigRepositoriesQuery(sourceId: string) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.configMap.repositories(sourceId),
    queryFn: async () => {
      const params = new URLSearchParams({ source_id: sourceId });
      const response = await apiCall<{ repositories: ConfigRepository[] }>(
        `config-map/repositories?${params}`,
        { method: "GET" },
      );
      return response.repositories;
    },
    enabled: sourceId !== "",
    staleTime: 5 * 60 * 1000,
  });
}

export function useConfigMapQuery(request: ConfigMapRequest | null) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.configMap.map(request),
    queryFn: () => {
      const params = new URLSearchParams({
        source_id: request!.sourceId,
        device_name: request!.deviceName,
        kind: request!.kind,
        repository: request!.repository,
      });
      return apiCall<ConfigMapData>(`config-map?${params}`, { method: "GET" });
    },
    enabled: request !== null,
    // Reading pulls the repository: do not repeat it because the window got focus.
    staleTime: 5 * 60 * 1000,
    // Coming back from another page shows the map at once.
    gcTime: 30 * 60 * 1000,
    refetchOnWindowFocus: false,
    retry: false,
  });
}
