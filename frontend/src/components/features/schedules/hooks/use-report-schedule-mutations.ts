"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";

import { useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { queryKeys } from "@/lib/query-keys";

import type {
  ReportSchedule,
  ReportScheduleInput,
  ReportScheduleRun,
} from "../types/report-schedule";

const JSON_HEADERS = { "Content-Type": "application/json" };

export function useReportScheduleMutations() {
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const invalidate = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: queryKeys.reportSchedules.all });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.all });
  }, [queryClient]);

  const onError = useCallback(
    (error: Error) => toast({ description: error.message, variant: "destructive" }),
    [toast],
  );

  const createSchedule = useMutation({
    mutationFn: (data: ReportScheduleInput) =>
      apiCall<ReportSchedule>("report-schedules", {
        method: "POST",
        headers: JSON_HEADERS,
        body: JSON.stringify(data),
      }),
    onSuccess: () => {
      invalidate();
      toast({ description: "Schedule created." });
    },
    onError,
  });

  const updateSchedule = useMutation({
    mutationFn: ({ id, data }: { id: number; data: ReportScheduleInput }) =>
      apiCall<ReportSchedule>(`report-schedules/${id}`, {
        method: "PUT",
        headers: JSON_HEADERS,
        body: JSON.stringify(data),
      }),
    onSuccess: () => {
      invalidate();
      toast({ description: "Schedule saved." });
    },
    onError,
  });

  const deleteSchedule = useMutation({
    mutationFn: (id: number) => apiCall<void>(`report-schedules/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      invalidate();
      toast({ description: "Schedule removed." });
    },
    onError,
  });

  const runNow = useMutation({
    mutationFn: (id: number) =>
      apiCall<ReportScheduleRun>(`report-schedules/${id}/run`, { method: "POST" }),
    onSuccess: (run) => {
      invalidate();
      if (run.status === "failed") {
        toast({
          title: "Report could not start",
          description: run.error ?? "The execution failed before it started.",
          variant: "destructive",
        });
        return;
      }
      toast({ title: "Report queued", description: "See the history for the result." });
    },
    onError,
  });

  return useMemo(
    () => ({ createSchedule, updateSchedule, deleteSchedule, runNow }),
    [createSchedule, updateSchedule, deleteSchedule, runNow],
  );
}
