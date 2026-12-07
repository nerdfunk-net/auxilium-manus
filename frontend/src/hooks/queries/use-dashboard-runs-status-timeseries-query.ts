"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import type {
  DashboardRunsStatusTimeseriesResponse,
  RunsGranularity,
  RunsRange,
} from "@/components/features/dashboard/types/dashboard-api";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

export function useDashboardRunsStatusTimeseriesQuery(
  granularity: RunsGranularity,
  range: RunsRange,
) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.runsStatusTimeseries(granularity, range),
    queryFn: () =>
      apiCall<DashboardRunsStatusTimeseriesResponse>(
        `dashboard/runs-status-timeseries?granularity=${granularity}&range=${range}`,
        { method: "GET" },
      ),
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}
