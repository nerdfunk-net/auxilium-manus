import type { WidgetSettings } from "@/components/features/dashboard/types/dashboard";
import type { Presentation } from "@/components/features/reports/types/report-definition";
import type { ReportQuerySpec } from "@/components/features/reports/types/report-query";

const PRESENTATIONS: readonly Presentation[] = [
  "table",
  "number",
  "bar",
  "line",
];
const TIME_BUCKET = "time_bucket";

export interface ReportDataSettings {
  /** null until the user has defined a query (or when the saved one is unusable). */
  query: ReportQuerySpec | null;
  presentation: Presentation;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim() !== "";
}

function isListOf(value: unknown, check: (item: unknown) => boolean): boolean {
  return Array.isArray(value) && value.every(check);
}

const MAX_LIMIT = 5000;

function isValidLimit(value: unknown): boolean {
  return (
    typeof value === "number" &&
    Number.isInteger(value) &&
    value >= 1 &&
    value <= MAX_LIMIT
  );
}

/**
 * Saved settings are user data: anything may be missing or hand-edited. This is only the shape
 * check that keeps the card from crashing; the backend validates the query itself (422 text is
 * shown in the card).
 */
function parseQuery(value: unknown): ReportQuerySpec | null {
  if (!isRecord(value)) return null;
  const scope = value.scope;
  const scopeOk =
    isRecord(scope) && (scope.kind === "latest" || scope.kind === "history");
  const listsOk =
    isListOf(value.filters, (f) => isRecord(f) && isNonEmptyString(f.field)) &&
    isListOf(value.metrics, (m) => isRecord(m) && isNonEmptyString(m.op)) &&
    isListOf(value.order_by, (o) => isRecord(o) && isNonEmptyString(o.key)) &&
    isListOf(value.group_by, isNonEmptyString) &&
    isListOf(value.select, isNonEmptyString);
  if (
    !isNonEmptyString(value.source) ||
    !isNonEmptyString(value.dataset) ||
    !scopeOk ||
    !listsOk ||
    !isValidLimit(value.limit)
  ) {
    return null;
  }
  return value as unknown as ReportQuerySpec;
}

export function parsePresentation(value: unknown): Presentation | null {
  return typeof value === "string" &&
    (PRESENTATIONS as readonly string[]).includes(value)
    ? (value as Presentation)
    : null;
}

/**
 * A bar or line chart draws one category axis (the first column) and numeric series, so it can
 * only show a query with exactly one group field. More groups need a pivot the renderer lacks.
 */
export function canDrawChart(query: ReportQuerySpec): boolean {
  return query.metrics.length > 0 && query.group_by.length === 1;
}

/** A presentation that fits what the query returns; the user can change it afterwards. */
export function defaultPresentation(query: ReportQuerySpec): Presentation {
  if (query.metrics.length === 0) return "table";
  if (query.group_by.length === 0) return "number";
  if (!canDrawChart(query)) return "table";
  return query.group_by[0] === TIME_BUCKET ? "line" : "bar";
}

/** The presentations worth offering for a query (a chart it cannot draw is left out). */
export function presentationOptions(
  query: ReportQuerySpec,
  all: readonly Presentation[],
): Presentation[] {
  return all.filter(
    (option) => (option !== "bar" && option !== "line") || canDrawChart(query),
  );
}

export function parseReportDataSettings(
  settings: WidgetSettings | undefined,
): ReportDataSettings {
  const query = parseQuery(settings?.query);
  const saved = parsePresentation(settings?.presentation);
  return {
    query,
    presentation: saved ?? (query ? defaultPresentation(query) : "table"),
  };
}
