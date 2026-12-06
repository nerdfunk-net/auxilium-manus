"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import type {
  DashboardRunsTimeseriesResponse,
  RunsGranularity,
  RunsRange,
} from "@/components/features/dashboard/types/dashboard-api";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

export function useDashboardRunsTimeseriesQuery(granularity: RunsGranularity, range: RunsRange) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.runsTimeseries(granularity, range),
    queryFn: () =>
      apiCall<DashboardRunsTimeseriesResponse>(
        `dashboard/runs-timeseries?granularity=${granularity}&range=${range}`,
        { method: "GET" },
      ),
    // Keep the old bars on screen while a new granularity/range loads.
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}
