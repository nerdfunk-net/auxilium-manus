"use client";

import { BarChart3, Bell, CalendarClock, History, PieChart } from "lucide-react";
import dynamic from "next/dynamic";

import { NotificationsWidget } from "@/components/features/dashboard/widgets/notifications-widget";
import { RecentRunsWidget } from "@/components/features/dashboard/widgets/recent-runs-widget";
import { SchedulesWidget } from "@/components/features/dashboard/widgets/schedules-widget";
import type { WidgetDefinition, WidgetId } from "@/components/features/dashboard/types/dashboard";

// Recharts is ~270 KB: load it only when the dashboard actually shows this widget (Q5-02).
const JobStatisticsWidget = dynamic(
  () =>
    import("@/components/features/dashboard/widgets/job-statistics-widget").then(
      (m) => m.JobStatisticsWidget,
    ),
  { ssr: false },
);

const RunsOverTimeWidget = dynamic(
  () =>
    import("@/components/features/dashboard/widgets/runs-over-time-widget").then(
      (m) => m.RunsOverTimeWidget,
    ),
  { ssr: false },
);

export const WIDGET_REGISTRY: Record<WidgetId, WidgetDefinition> = {
  schedules: {
    id: "schedules",
    title: "Schedules",
    description: "Active workflow schedules and next run times",
    icon: CalendarClock,
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    component: SchedulesWidget,
  },
  "recent-runs": {
    id: "recent-runs",
    title: "Recent Runs",
    description: "Recent workflow run history",
    icon: History,
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    component: RecentRunsWidget,
  },
  notifications: {
    id: "notifications",
    title: "Notifications",
    description: "Recent notifications from workflow runs",
    icon: Bell,
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    component: NotificationsWidget,
  },
  "job-statistics": {
    id: "job-statistics",
    title: "Job Statistics",
    description: "Per-job device success/failure breakdown for the latest run",
    icon: PieChart,
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    component: JobStatisticsWidget,
  },
  "runs-over-time": {
    id: "runs-over-time",
    title: "Runs over Time",
    description: "Workflow runs per hour, day, week or month, one colour per workflow",
    icon: BarChart3,
    defaultSize: { w: 10, h: 7, minW: 4, minH: 5 },
    component: RunsOverTimeWidget,
  },
};
