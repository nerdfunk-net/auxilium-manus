"use client";

import {
  KpiTile,
  percentDelta,
  pointsDelta,
} from "@/components/features/dashboard/components/kpi-tile";
import type {
  DashboardKpiWindow,
  DashboardRunKpisResponse,
} from "@/components/features/dashboard/types/dashboard-api";
import { useDashboardRunKpisQuery } from "@/hooks/queries/use-dashboard-run-kpis-query";

const CAPTION = "last 7 days";

function successRate(window: DashboardKpiWindow): number {
  const finished = window.success + window.failed;
  return finished === 0 ? 0 : (window.success / finished) * 100;
}

function useKpis() {
  const { data, isLoading } = useDashboardRunKpisQuery("7d");
  return { data: data as DashboardRunKpisResponse | undefined, isLoading };
}

export function KpiRunsWidget() {
  const { data, isLoading } = useKpis();
  return (
    <KpiTile
      caption={CAPTION}
      delta={
        data
          ? percentDelta(data.current.total, data.previous.total, true)
          : null
      }
      isLoading={isLoading}
      label="Workflow runs"
      value={String(data?.current.total ?? 0)}
    />
  );
}

export function KpiSuccessRateWidget() {
  const { data, isLoading } = useKpis();
  const finished = data ? data.current.success + data.current.failed : 0;
  return (
    <KpiTile
      caption={CAPTION}
      delta={
        data && finished > 0
          ? pointsDelta(successRate(data.current), successRate(data.previous))
          : null
      }
      isLoading={isLoading}
      label="Success rate"
      value={
        finished === 0 ? "–" : `${Math.round(successRate(data!.current))}%`
      }
    />
  );
}

export function KpiFailedWidget() {
  const { data, isLoading } = useKpis();
  return (
    <KpiTile
      caption={CAPTION}
      delta={
        data
          ? percentDelta(data.current.failed, data.previous.failed, false)
          : null
      }
      isLoading={isLoading}
      label="Failed runs"
      value={String(data?.current.failed ?? 0)}
    />
  );
}

export function KpiWorkflowsWidget() {
  const { data, isLoading } = useKpis();
  return (
    <KpiTile
      caption={CAPTION}
      delta={
        data
          ? percentDelta(data.current.workflows, data.previous.workflows, true)
          : null
      }
      isLoading={isLoading}
      label="Active workflows"
      value={String(data?.current.workflows ?? 0)}
    />
  );
}

export function KpiSchedulesWidget() {
  const { data, isLoading } = useKpis();
  return (
    <KpiTile
      isLoading={isLoading}
      label="Active schedules"
      value={String(data?.active_schedules ?? 0)}
    />
  );
}
