"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  DashboardRunKpisResponse,
  RunsRange,
} from "@/components/features/dashboard/types/dashboard-api";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

// All KPI tiles share this one query (same key), so five tiles cost one request.
export function useDashboardRunKpisQuery(range: RunsRange = "7d") {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.runKpis(range),
    queryFn: () =>
      apiCall<DashboardRunKpisResponse>(`dashboard/run-kpis?range=${range}`, { method: "GET" }),
    staleTime: 30 * 1000,
  });
}
