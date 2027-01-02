"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type {
  DeviceFunctionSettings,
  ResolveDevice,
} from "@/components/features/topology-map/types/device-functions";
import type { DeviceFunction } from "@/components/features/topology-map/types/layout";
import { useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { queryKeys } from "@/lib/query-keys";

const PATH = "topology-map/device-functions";

export function useDeviceFunctionsQuery() {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.topologyMap.deviceFunctions(),
    queryFn: () => apiCall<DeviceFunctionSettings>(PATH),
    staleTime: 30 * 1000,
  });
}

/** The function of each of these devices, by the saved rules. */
export function useResolvedFunctionsQuery(
  sourceId: string,
  devices: ResolveDevice[],
) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.topologyMap.resolvedFunctions(sourceId, devices),
    queryFn: () =>
      apiCall<{
        functions: Record<string, DeviceFunction>;
        /** Rules that could not be applied. */
        warnings?: string[];
      }>(`${PATH}/resolve`, {
        method: "POST",
        body: JSON.stringify({ source_id: sourceId, devices }),
      }),
    enabled: sourceId !== "" && devices.length > 0,
    staleTime: 60 * 1000,
    retry: false,
  });
}

export function useSaveDeviceFunctions() {
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  return useMutation({
    mutationFn: (settings: DeviceFunctionSettings) =>
      apiCall<DeviceFunctionSettings>(PATH, {
        method: "PUT",
        body: JSON.stringify(settings),
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.topologyMap.deviceFunctions(), saved);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.topologyMap.allResolvedFunctions(),
      });
      toast({
        title: "Saved",
        description: "The device functions are saved.",
      });
    },
  });
}
