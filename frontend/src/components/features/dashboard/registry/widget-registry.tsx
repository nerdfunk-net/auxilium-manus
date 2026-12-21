"use client";

import {
  Activity,
  BarChart3,
  Bell,
  CalendarClock,
  CalendarDays,
  CheckCircle2,
  Database,
  FileBarChart,
  Hash,
  History,
  LineChart,
  PieChart,
  XCircle,
} from "lucide-react";
import dynamic from "next/dynamic";

import {
  KpiFailedWidget,
  KpiRunsWidget,
  KpiSchedulesWidget,
  KpiSuccessRateWidget,
  KpiWorkflowsWidget,
} from "@/components/features/dashboard/widgets/kpi-widgets";
import { NotificationsWidget } from "@/components/features/dashboard/widgets/notifications-widget";
import { RecentRunsWidget } from "@/components/features/dashboard/widgets/recent-runs-widget";
import { SchedulesWidget } from "@/components/features/dashboard/widgets/schedules-widget";
import type {
  WidgetDefinition,
  WidgetId,
} from "@/components/features/dashboard/types/dashboard";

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

const KPI_TILE_SIZE = { w: 2, h: 2, minW: 2, minH: 2 };

const ScheduleCalendarWidget = dynamic(
  () =>
    import("@/components/features/dashboard/widgets/schedule-calendar-widget").then(
      (m) => m.ScheduleCalendarWidget,
    ),
  { ssr: false },
);

const RunsByStatusWidget = dynamic(
  () =>
    import("@/components/features/dashboard/widgets/runs-by-status-widget").then(
      (m) => m.RunsByStatusWidget,
    ),
  { ssr: false },
);

const DeviceDataWidget = dynamic(
  () =>
    import("@/components/features/dashboard/widgets/device-data-widget").then(
      (m) => m.DeviceDataWidget,
    ),
  { ssr: false },
);

const ReportDataWidget = dynamic(
  () =>
    import("@/components/features/dashboard/widgets/report-data-widget").then(
      (m) => m.ReportDataWidget,
    ),
  { ssr: false },
);

export const WIDGET_REGISTRY: Record<WidgetId, WidgetDefinition> = {
  schedules: {
    id: "schedules",
    title: "Schedules",
    description: "Active workflow schedules and next run times",
    icon: CalendarClock,
    category: "planning",
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    component: SchedulesWidget,
  },
  "recent-runs": {
    id: "recent-runs",
    title: "Recent Runs",
    description: "Recent workflow run history",
    icon: History,
    category: "activity",
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    component: RecentRunsWidget,
  },
  notifications: {
    id: "notifications",
    title: "Notifications",
    description: "Recent notifications from workflow runs",
    icon: Bell,
    category: "activity",
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    component: NotificationsWidget,
  },
  "job-statistics": {
    id: "job-statistics",
    title: "Job Statistics",
    description: "Per-job device success/failure breakdown for the latest run",
    icon: PieChart,
    category: "charts",
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    multiInstance: true,
    component: JobStatisticsWidget,
  },
  "runs-over-time": {
    id: "runs-over-time",
    title: "Runs over Time",
    description:
      "Workflow runs per hour, day, week or month, one colour per workflow",
    icon: BarChart3,
    category: "charts",
    defaultSize: { w: 10, h: 7, minW: 4, minH: 5 },
    component: RunsOverTimeWidget,
  },
  "runs-by-status": {
    id: "runs-by-status",
    title: "Runs by Status",
    description: "Succeeded, failed, cancelled and running workflow runs over time",
    icon: LineChart,
    category: "charts",
    defaultSize: { w: 10, h: 7, minW: 4, minH: 5 },
    component: RunsByStatusWidget,
  },
  "device-data": {
    id: "device-data",
    title: "Stored Data",
    description:
      "Count, sum or show any attribute that a workflow stored with Store in DB, for example devices per status",
    icon: Database,
    category: "charts",
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    multiInstance: true,
    component: DeviceDataWidget,
  },
  "report-data": {
    id: "report-data",
    title: "Report Data",
    description:
      "A Reports query as a card: counts, sums, averages, trends over time or a table of what Store for Report collected",
    icon: FileBarChart,
    category: "charts",
    defaultSize: { w: 5, h: 6, minW: 3, minH: 4 },
    multiInstance: true,
    component: ReportDataWidget,
  },
  "schedule-calendar": {
    id: "schedule-calendar",
    title: "Schedule Calendar",
    description: "Past scheduled runs with start and stop, and planned runs by start time",
    icon: CalendarDays,
    category: "planning",
    defaultSize: { w: 10, h: 10, minW: 5, minH: 7 },
    component: ScheduleCalendarWidget,
  },
  "kpi-runs": {
    id: "kpi-runs",
    title: "Workflow Runs",
    description:
      "Number of runs in the last 7 days, compared with the 7 days before",
    icon: Hash,
    category: "kpis",
    variant: "tile",
    defaultSize: KPI_TILE_SIZE,
    component: KpiRunsWidget,
  },
  "kpi-success-rate": {
    id: "kpi-success-rate",
    title: "Success Rate",
    description: "Share of finished runs that succeeded, last 7 days",
    icon: CheckCircle2,
    category: "kpis",
    variant: "tile",
    defaultSize: KPI_TILE_SIZE,
    component: KpiSuccessRateWidget,
  },
  "kpi-failed": {
    id: "kpi-failed",
    title: "Failed Runs",
    description:
      "Failed runs in the last 7 days, compared with the 7 days before",
    icon: XCircle,
    category: "kpis",
    variant: "tile",
    defaultSize: KPI_TILE_SIZE,
    component: KpiFailedWidget,
  },
  "kpi-workflows": {
    id: "kpi-workflows",
    title: "Active Workflows",
    description: "Distinct workflows that ran in the last 7 days",
    icon: Activity,
    category: "kpis",
    variant: "tile",
    defaultSize: KPI_TILE_SIZE,
    component: KpiWorkflowsWidget,
  },
  "kpi-schedules": {
    id: "kpi-schedules",
    title: "Active Schedules",
    description: "Number of enabled schedules",
    icon: CalendarClock,
    category: "kpis",
    variant: "tile",
    defaultSize: KPI_TILE_SIZE,
    component: KpiSchedulesWidget,
  },
};
