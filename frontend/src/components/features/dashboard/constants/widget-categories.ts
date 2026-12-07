export type WidgetCategory = "kpis" | "charts" | "activity" | "planning";

/** Order and labels of the categories in the Add card panel. */
export const WIDGET_CATEGORIES: readonly { id: WidgetCategory; label: string }[] = [
  { id: "kpis", label: "Key figures" },
  { id: "charts", label: "Charts" },
  { id: "activity", label: "Activity" },
  { id: "planning", label: "Planning" },
];
