"use client";

import { useQuery } from "@tanstack/react-query";

import type { DashboardDeviceDataKeysResponse } from "@/components/features/dashboard/types/dashboard-api";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

export function useDashboardDeviceDataKeysQuery() {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.deviceDataKeys(),
    queryFn: () =>
      apiCall<DashboardDeviceDataKeysResponse>("dashboard/device-data/keys", {
        method: "GET",
      }),
    staleTime: 30 * 1000,
  });
}
