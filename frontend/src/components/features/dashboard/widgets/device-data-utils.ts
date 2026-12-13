import type {
  DashboardDeviceDataGroup,
  DashboardDeviceDataResponse,
  DeviceDataMode,
  DeviceDataQueryParams,
} from "@/components/features/dashboard/types/dashboard-api";
import type { WidgetSettings } from "@/components/features/dashboard/types/dashboard";

export interface DeviceDataModeOption {
  value: DeviceDataMode;
  label: string;
  hint: string;
}

export const DEVICE_DATA_MODES: readonly DeviceDataModeOption[] = [
  {
    value: "count_by_value",
    label: "Count by value",
    hint: "Devices per attribute value",
  },
  {
    value: "count_records",
    label: "Count devices",
    hint: "Devices that stored this key",
  },
  { value: "sum", label: "Sum", hint: "Sum of a numeric attribute" },
  { value: "avg", label: "Average", hint: "Average of a numeric attribute" },
  { value: "min", label: "Minimum", hint: "Smallest numeric value" },
  { value: "max", label: "Maximum", hint: "Largest numeric value" },
  {
    value: "value",
    label: "Show value",
    hint: "The value of one device, or the latest one",
  },
];

const MODE_VALUES = new Set<string>(
  DEVICE_DATA_MODES.map((option) => option.value),
);

export const DEFAULT_DEVICE_DATA_MODE: DeviceDataMode = "count_by_value";

export const NUMERIC_MODES: ReadonlySet<DeviceDataMode> = new Set([
  "sum",
  "avg",
  "min",
  "max",
]);

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

export function parseDeviceDataMode(value: unknown): DeviceDataMode {
  return typeof value === "string" && MODE_VALUES.has(value)
    ? (value as DeviceDataMode)
    : DEFAULT_DEVICE_DATA_MODE;
}

/** Saved settings are user data: anything may be missing or hand-edited. */
export function parseDeviceDataSettings(
  settings: WidgetSettings | undefined,
): DeviceDataQueryParams {
  return {
    storageKey: text(settings?.storageKey),
    mode: parseDeviceDataMode(settings?.mode),
    attributePath: text(settings?.attributePath),
    matchValue: text(settings?.matchValue),
    deviceName: text(settings?.deviceName),
  };
}

/** Browser locale, like the timestamp shown next to a single value. */
export function formatNumber(value: number): string {
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

export interface DonutSlice {
  /** Unique per chart: the folded bucket is told apart by position, not by its label. */
  id: string;
  name: string;
  value: number;
  fill: string;
}

const PALETTE_SIZE = 7;

/** The folded "Other" group keeps the neutral last colour; the rest cycle through the palette. */
export function buildDonutSlices(
  groups: readonly DashboardDeviceDataGroup[],
): DonutSlice[] {
  return groups.map((group, index) => ({
    id: group.other ? "other" : `value-${index}`,
    name: group.value,
    value: group.count,
    fill: group.other
      ? "var(--chart-8)"
      : `var(--chart-${(index % PALETTE_SIZE) + 1})`,
  }));
}

export function totalOfGroups(
  groups: readonly DashboardDeviceDataGroup[],
): number {
  return groups.reduce((sum, group) => sum + group.count, 0);
}

/** One line under the result: what was measured and what was left out. */
export function describeResult(
  params: DeviceDataQueryParams,
  data: DashboardDeviceDataResponse,
): string {
  const target = params.attributePath || params.storageKey;
  const parts: string[] = [];
  if (data.mode === "count_by_value" && data.matched !== null) {
    parts.push(`devices where ${target} = ${params.matchValue}`);
  } else if (data.mode === "count_records") {
    parts.push(`devices with ${params.storageKey}`);
  } else if (NUMERIC_MODES.has(data.mode)) {
    parts.push(`${data.mode} of ${target} over ${data.matched ?? 0} devices`);
  } else if (data.mode === "count_by_value") {
    parts.push(`devices by ${target}`);
  } else if (data.mode === "value") {
    parts.push(
      params.deviceName
        ? `${target} of ${params.deviceName}`
        : `${target}, most recently stored`,
    );
  }
  if (data.skipped > 0) parts.push(`${data.skipped} without a usable value`);
  if (data.truncated)
    parts.push("partial: record cap reached or values folded into Other");
  return parts.join(" · ");
}
