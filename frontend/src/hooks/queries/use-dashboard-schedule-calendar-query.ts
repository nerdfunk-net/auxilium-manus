"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import type { ScheduleCalendarResponse } from "@/components/features/schedules/types/schedule-calendar";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

/** Past scheduled runs and planned fires between two ISO instants (at most 100 days apart). */
export function useDashboardScheduleCalendarQuery(range: { start: string; end: string } | null) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.dashboard.scheduleCalendar(range?.start, range?.end),
    queryFn: () =>
      apiCall<ScheduleCalendarResponse>(
        `dashboard/schedule-calendar?start=${encodeURIComponent(range!.start)}&end=${encodeURIComponent(range!.end)}`,
        { method: "GET" },
      ),
    enabled: range !== null,
    // Keep the old events on screen while the next month / week loads.
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });
}
