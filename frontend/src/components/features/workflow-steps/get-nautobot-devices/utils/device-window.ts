/**
 * Optional subset ("window") of the devices a Get from Nautobot step resolves.
 *
 * Mirrors `_parse_window` / `_apply_window` in
 * `backend/workflow_steps/get_nautobot_devices/executor.py`. With a limit or an
 * offset the devices are sorted by name (then id) and the slice
 * `[offset, offset + limit)` is kept. A value the run would reject is reported
 * as invalid here too, never silently treated as "not set" (REVIEW R-02).
 */

export const LIMIT_KEY = "limit";
export const OFFSET_KEY = "offset";

export interface DeviceWindow {
  /** Maximum number of devices, or `null` for no limit. */
  limit: number | null;
  /** Index of the first device kept (0 = start). */
  offset: number;
}

export type DeviceWindowParse =
  | { ok: true; window: DeviceWindow }
  | { ok: false; errors: string[] };

export const NO_WINDOW: DeviceWindow = { limit: null, offset: 0 };

/**
 * Whole-number text as Python's `int()` reads it (ASCII digits): optional sign,
 * single underscores between digits. `"2.0"` and `"2e1"` are rejected, as in Python.
 */
const INT_TEXT = /^[+-]?\d+(?:_\d+)*$/;

type ParsedValue = { ok: true; value: number | null } | { ok: false };

function isBlank(raw: unknown): boolean {
  return raw === undefined || raw === null || (typeof raw === "string" && !raw.trim());
}

/** One config value, with the rules of `parse_int_flag`; blank is `null`. */
export function parseWindowValue(raw: unknown, minimum: number): ParsedValue {
  if (isBlank(raw)) return { ok: true, value: null };
  let value: number;
  if (typeof raw === "number") {
    value = raw;
  } else if (typeof raw === "string" && INT_TEXT.test(raw.trim())) {
    value = Number(raw.trim().replaceAll("_", ""));
  } else {
    return { ok: false }; // booleans, objects, and text that is not a whole number
  }
  if (!Number.isSafeInteger(value) || value < minimum) return { ok: false };
  return { ok: true, value };
}

/** The window stored in a step config, or the errors that would fail the run. */
export function parseDeviceWindow(config: Record<string, unknown>): DeviceWindowParse {
  const limit = parseWindowValue(config[LIMIT_KEY], 1);
  const offset = parseWindowValue(config[OFFSET_KEY], 0);
  if (limit.ok && offset.ok) {
    return { ok: true, window: { limit: limit.value, offset: offset.value ?? 0 } };
  }
  const errors: string[] = [];
  if (!limit.ok) errors.push("Limit must be a whole number of at least 1.");
  if (!offset.ok) errors.push("Offset must be a whole number of at least 0.");
  return { ok: false, errors };
}

export function hasWindow(window: DeviceWindow): boolean {
  return window.limit !== null || window.offset > 0;
}

interface NamedDevice {
  id: string;
  name: string | null;
}

/**
 * Unicode code-point order, as Python compares strings. Plain `<` compares UTF-16
 * code units and orders names outside the BMP differently (REVIEW R-03).
 */
export function compareCodePoints(a: string, b: string): number {
  const left = Array.from(a);
  const right = Array.from(b);
  const length = Math.min(left.length, right.length);
  for (let index = 0; index < length; index += 1) {
    const diff = left[index].codePointAt(0)! - right[index].codePointAt(0)!;
    if (diff !== 0) return diff;
  }
  return left.length - right.length;
}

export function applyDeviceWindow<T extends NamedDevice>(
  devices: readonly T[],
  window: DeviceWindow,
): readonly T[] {
  if (!hasWindow(window)) return devices;
  const ordered = [...devices].sort(
    (a, b) => compareCodePoints(a.name ?? "", b.name ?? "") || compareCodePoints(a.id, b.id),
  );
  const end = window.limit === null ? undefined : window.offset + window.limit;
  return ordered.slice(window.offset, end);
}
