import { WIDGET_REGISTRY } from "@/components/features/dashboard/registry/widget-registry";
import type {
  DashboardBreakpoint,
  DashboardLayoutDoc,
  WidgetId,
  WidgetSettings,
} from "@/components/features/dashboard/types/dashboard";

/**
 * A layout item id is an instance id: the card id for the first instance (what older layouts
 * saved) or `<cardId>#<n>` for further instances of a `multiInstance` card. `widgetSettings`
 * is keyed by the same instance id. This module is the one place that knows the format.
 */
const INSTANCE_SEPARATOR = "#";
const ALL_BREAKPOINTS: readonly DashboardBreakpoint[] = ["lg", "md", "sm", "xs", "xxs"];

function splitInstanceId(instanceId: string): { base: string; n: number } {
  const at = instanceId.indexOf(INSTANCE_SEPARATOR);
  if (at < 0) return { base: instanceId, n: 1 };
  const n = Number(instanceId.slice(at + 1));
  return { base: instanceId.slice(0, at), n: Number.isInteger(n) && n > 1 ? n : 1 };
}

export function baseWidgetId(instanceId: string): WidgetId | null {
  const { base } = splitInstanceId(instanceId);
  return Object.prototype.hasOwnProperty.call(WIDGET_REGISTRY, base) ? (base as WidgetId) : null;
}

/** A layout id the grid may render: a known card, and a `#n` copy only of a multi-instance card. */
export function isRenderableInstance(instanceId: string): boolean {
  const base = baseWidgetId(instanceId);
  if (!base) return false;
  return instanceId === base || WIDGET_REGISTRY[base].multiInstance === true;
}

export function countInstances(base: WidgetId, instanceIds: readonly string[]): number {
  return instanceIds.filter((id) => splitInstanceId(id).base === base).length;
}

export function nextInstanceId(base: WidgetId, instanceIds: readonly string[]): string {
  if (!instanceIds.includes(base)) return base;
  const highest = instanceIds
    .map(splitInstanceId)
    .filter((parts) => parts.base === base)
    .reduce((max, parts) => Math.max(max, parts.n), 1);
  return `${base}${INSTANCE_SEPARATOR}${highest + 1}`;
}

export function layoutInstanceIds(doc: DashboardLayoutDoc): string[] {
  return (doc.layouts.lg ?? doc.layouts.md ?? []).map((item) => item.i);
}

export function addInstanceToLayout(doc: DashboardLayoutDoc, base: WidgetId): DashboardLayoutDoc {
  const definition = WIDGET_REGISTRY[base];
  const existing = layoutInstanceIds(doc);
  // A single-instance card is added once; a second copy would only be a hidden `#n` id.
  if (!definition.multiInstance && existing.includes(base)) return doc;
  const instanceId = nextInstanceId(base, existing);
  const layouts = { ...doc.layouts };
  for (const breakpoint of ALL_BREAKPOINTS) {
    const items = layouts[breakpoint] ?? [];
    layouts[breakpoint] = [...items, { i: instanceId, x: 0, y: Infinity, ...definition.defaultSize }];
  }
  const n = splitInstanceId(instanceId).n;
  // A further instance gets a numbered title so the cards can be told apart until renamed.
  const seeded: Record<string, WidgetSettings> =
    n > 1 ? { [instanceId]: { title: `${definition.title} ${n}` } } : {};
  return { ...doc, layouts, widgetSettings: { ...doc.widgetSettings, ...seeded } };
}

export function removeInstanceFromLayout(
  doc: DashboardLayoutDoc,
  instanceId: string,
): DashboardLayoutDoc {
  const layouts = { ...doc.layouts };
  for (const breakpoint of ALL_BREAKPOINTS) {
    const items = layouts[breakpoint];
    if (items) layouts[breakpoint] = items.filter((item) => item.i !== instanceId);
  }
  const widgetSettings = Object.fromEntries(
    Object.entries(doc.widgetSettings ?? {}).filter(([key]) => key !== instanceId),
  );
  return { ...doc, layouts, widgetSettings };
}
