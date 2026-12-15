"use client";

import { useQuery } from "@tanstack/react-query";

import type {
  QueryResult,
  ReportQuerySpec,
} from "@/components/features/reports/types/report-query";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

/**
 * Runs a saved report query for the Report Data dashboard card. It is the Reports app's query
 * endpoint (`reports:read`, rate limited), a read sent as POST, so it is a query keyed by the spec.
 */
export function useDashboardReportDataQuery(query: ReportQuerySpec | null) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.reportData(query ?? undefined),
    queryFn: () =>
      apiCall<QueryResult>(
        `reports/sources/${encodeURIComponent(query?.source ?? "")}/query`,
        {
          method: "POST",
          body: JSON.stringify(query),
        },
      ),
    enabled: query !== null,
    staleTime: 30 * 1000,
  });
}
