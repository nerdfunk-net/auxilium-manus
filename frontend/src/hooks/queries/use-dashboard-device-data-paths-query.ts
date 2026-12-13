"use client";

import { useQuery } from "@tanstack/react-query";

import type { DashboardDeviceDataPathsResponse } from "@/components/features/dashboard/types/dashboard-api";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

export function useDashboardDeviceDataPathsQuery(storageKey: string) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.deviceDataPaths(storageKey),
    queryFn: () =>
      apiCall<DashboardDeviceDataPathsResponse>(
        `dashboard/device-data/paths?storage_key=${encodeURIComponent(storageKey)}`,
        { method: "GET" },
      ),
    enabled: storageKey !== "",
    staleTime: 30 * 1000,
  });
}
