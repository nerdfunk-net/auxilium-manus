"use client";

import { useQuery } from "@tanstack/react-query";

import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

import type { ReportSchedule, ReportScheduleRun } from "../types/report-schedule";

const POLL_MS = 3000;
const DEFAULT_OPTIONS: { enabled?: boolean } = {};

export function useReportSchedulesQuery({ enabled = true } = DEFAULT_OPTIONS) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.reportSchedules.list(),
    queryFn: () => apiCall<ReportSchedule[]>("report-schedules", { method: "GET" }),
    enabled,
    staleTime: 30 * 1000,
  });
}

/** The history of one schedule; polls while an execution is still open. */
export function useReportScheduleRunsQuery(scheduleId: number) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.reportSchedules.runs(scheduleId),
    queryFn: () =>
      apiCall<ReportScheduleRun[]>(`report-schedules/${scheduleId}/runs`, { method: "GET" }),
    refetchInterval: (query) =>
      query.state.data?.some((run) => run.status === "queued" || run.status === "running")
        ? POLL_MS
        : false,
    staleTime: 0,
  });
}
