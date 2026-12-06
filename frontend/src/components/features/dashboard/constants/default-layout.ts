import { WIDGET_REGISTRY } from "@/components/features/dashboard/registry/widget-registry";
import type {
  DashboardLayoutDoc,
  DashboardLayoutItem,
  WidgetId,
} from "@/components/features/dashboard/types/dashboard";

const KPI_IDS: readonly WidgetId[] = [
  "kpi-runs",
  "kpi-success-rate",
  "kpi-failed",
  "kpi-workflows",
  "kpi-schedules",
];

/**
 * Default dashboard: a KPI tile row, the runs chart across the full width, then the two
 * lists side by side. `cols` is the grid width of the breakpoint (see dashboard-grid.tsx);
 * tiles wrap to further rows where the row is too narrow, and the lists stack on narrow grids.
 */
function layoutFor(cols: number): DashboardLayoutItem[] {
  const items: DashboardLayoutItem[] = [];
  const tile = WIDGET_REGISTRY["kpi-runs"].defaultSize;
  const perRow = Math.max(1, Math.floor(cols / tile.w));
  KPI_IDS.forEach((id, index) => {
    items.push({
      i: id,
      x: (index % perRow) * tile.w,
      y: Math.floor(index / perRow) * tile.h,
      ...tile,
    });
  });
  let y = Math.ceil(KPI_IDS.length / perRow) * tile.h;

  const chart = WIDGET_REGISTRY["runs-over-time"].defaultSize;
  items.push({ i: "runs-over-time", x: 0, y, ...chart, w: cols });
  y += chart.h;

  const listSize = WIDGET_REGISTRY.schedules.defaultSize;
  const sideBySide = cols >= listSize.w * 2;
  const listWidth = sideBySide ? Math.floor(cols / 2) : cols;
  (["schedules", "recent-runs"] as const).forEach((id, index) => {
    const column = sideBySide ? index : 0;
    const row = sideBySide ? 0 : index;
    items.push({
      i: id,
      x: column * listWidth,
      y: y + row * listSize.h,
      ...listSize,
      w: listWidth,
    });
  });
  return items;
}

export const DEFAULT_LAYOUT: DashboardLayoutDoc = {
  version: 1,
  layouts: {
    lg: layoutFor(10),
    md: layoutFor(8),
    sm: layoutFor(6),
    xs: layoutFor(4),
    xxs: layoutFor(2),
  },
};
