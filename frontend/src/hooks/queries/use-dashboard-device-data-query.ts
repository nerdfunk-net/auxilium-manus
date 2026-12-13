"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  DashboardDeviceDataResponse,
  DeviceDataQueryParams,
} from "@/components/features/dashboard/types/dashboard-api";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

function buildSearch(params: DeviceDataQueryParams): string {
  const search = new URLSearchParams({
    storage_key: params.storageKey,
    mode: params.mode,
    attribute_path: params.attributePath,
  });
  if (params.matchValue) search.set("match_value", params.matchValue);
  if (params.deviceName) search.set("device_name", params.deviceName);
  return search.toString();
}

export function useDashboardDeviceDataQuery(
  params: DeviceDataQueryParams,
  enabled: boolean,
) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.deviceData(params),
    queryFn: () =>
      apiCall<DashboardDeviceDataResponse>(
        `dashboard/device-data?${buildSearch(params)}`,
        {
          method: "GET",
        },
      ),
    // A new key or path is a different query: show the spinner, never the previous result.
    enabled: enabled && params.storageKey !== "",
    staleTime: 30 * 1000,
  });
}
