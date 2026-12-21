"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { Layout } from "react-grid-layout/legacy";

import { DashboardGrid } from "@/components/features/dashboard/components/dashboard-grid";
import { DashboardToolbar } from "@/components/features/dashboard/components/dashboard-toolbar";
import { AddWidgetDialog } from "@/components/features/dashboard/dialogs/add-widget-dialog";
import { WIDGET_REGISTRY } from "@/components/features/dashboard/registry/widget-registry";
import { DEFAULT_LAYOUT } from "@/components/features/dashboard/constants/default-layout";
import type {
  DashboardBreakpoint,
  DashboardLayoutDoc,
  DashboardLayoutItem,
  WidgetId,
  WidgetSettings,
} from "@/components/features/dashboard/types/dashboard";
import {
  addInstanceToLayout,
  baseWidgetId,
  countInstances,
  layoutInstanceIds,
  removeInstanceFromLayout,
} from "@/components/features/dashboard/utils/widget-instances";
import { useDashboardLayoutMutations } from "@/hooks/queries/use-dashboard-layout-mutations";
import { useDashboardLayoutQuery } from "@/hooks/queries/use-dashboard-layout-query";
import { queryKeys } from "@/lib/query-keys";

function activeWidgetIdsOf(doc: DashboardLayoutDoc): Set<WidgetId> {
  const bases = layoutInstanceIds(doc).map(baseWidgetId);
  return new Set(bases.filter((base): base is WidgetId => base !== null));
}

function instanceCountsOf(doc: DashboardLayoutDoc): ReadonlyMap<WidgetId, number> {
  const ids = layoutInstanceIds(doc);
  const counts = new Map<WidgetId, number>();
  for (const base of activeWidgetIdsOf(doc)) counts.set(base, countInstances(base, ids));
  return counts;
}

export function DashboardPage() {
  const { data, isLoading } = useDashboardLayoutQuery();
  const { saveLayout } = useDashboardLayoutMutations();
  const queryClient = useQueryClient();

  const savedLayout = data?.layout ?? DEFAULT_LAYOUT;

  const [draftLayout, setDraftLayout] = useState<DashboardLayoutDoc | null>(null);
  const [isAddDialogOpen, setIsAddDialogOpen] = useState(false);

  const isEditing = draftLayout !== null;
  const displayedLayout = draftLayout ?? savedLayout;
  const activeWidgetIds = activeWidgetIdsOf(displayedLayout);
  const instanceCounts = instanceCountsOf(displayedLayout);
  const allAdded = Object.values(WIDGET_REGISTRY).every(
    (widget) => !widget.multiInstance && activeWidgetIds.has(widget.id),
  );

  const handleToggleEditing = () => {
    if (isEditing && draftLayout) {
      saveLayout.mutate({ layout: draftLayout });
      setDraftLayout(null);
    } else {
      setDraftLayout(savedLayout);
    }
  };

  const handleLayoutChange = (breakpoint: DashboardBreakpoint, items: Layout) => {
    if (!isEditing) return;
    const normalized: DashboardLayoutItem[] = items.map((item) => ({
      i: item.i,
      x: item.x,
      y: item.y,
      w: item.w,
      h: item.h,
      minW: item.minW,
      minH: item.minH,
    }));
    setDraftLayout((current) =>
      current
        ? { ...current, layouts: { ...current.layouts, [breakpoint]: normalized } }
        : current,
    );
  };

  const handleRemoveWidget = (id: string) => {
    setDraftLayout((current) => (current ? removeInstanceFromLayout(current, id) : current));
  };

  const handleWidgetSettingsChange = (id: string, patch: WidgetSettings) => {
    const merged: DashboardLayoutDoc = {
      ...displayedLayout,
      widgetSettings: {
        ...displayedLayout.widgetSettings,
        [id]: { ...displayedLayout.widgetSettings?.[id], ...patch },
      },
    };
    // Widget-instance settings (title, selected job) save immediately —
    // unlike grid position/size, they're not part of the "rearrange" edit
    // flow. If a layout edit is in progress, keep the draft in sync too so
    // a later explicit Save doesn't overwrite this with stale settings.
    if (isEditing) {
      setDraftLayout(merged);
    }
    saveLayout.mutate({ layout: merged });
  };

  const handleAddWidget = (id: WidgetId) => {
    setDraftLayout((current) => (current ? addInstanceToLayout(current, id) : current));
  };

  const handleReset = () => {
    setDraftLayout(DEFAULT_LAYOUT);
  };

  const handleRefresh = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.schedules() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.recentRuns() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.runsTimeseries() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.runsStatusTimeseries() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.scheduleCalendar() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.runKpis() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.notifications() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.reportData() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.deviceDataKeys() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.deviceDataPaths() });
    queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.deviceData() });
    queryClient.invalidateQueries({ queryKey: queryKeys.statistics.all });
  };

  if (isLoading) {
    return null;
  }

  return (
    <div className="flex h-full flex-col gap-4 overflow-y-auto p-6">
      <DashboardToolbar
        addDisabled={allAdded}
        isEditing={isEditing}
        onAddCard={() => setIsAddDialogOpen(true)}
        onRefresh={handleRefresh}
        onReset={handleReset}
        onToggleEditing={handleToggleEditing}
      />
      <DashboardGrid
        isEditing={isEditing}
        layout={displayedLayout}
        onLayoutChange={handleLayoutChange}
        onRemoveWidget={handleRemoveWidget}
        onWidgetSettingsChange={handleWidgetSettingsChange}
      />
      <AddWidgetDialog
        activeWidgetIds={activeWidgetIds}
        instanceCounts={instanceCounts}
        onAdd={handleAddWidget}
        onOpenChange={setIsAddDialogOpen}
        open={isAddDialogOpen}
      />
    </div>
  );
}
