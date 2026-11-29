/** Helpers shared by the canvas decorations' config readers (label, note). */

export const DECORATION_FONT_FAMILIES = ["sans", "serif", "mono"] as const;

export interface NumberLimits {
  min: number;
  max: number;
}

export function stringOr(value: unknown, fallback: string): string {
  return typeof value === "string" ? value : fallback;
}

/** A finite number clamped to `limits` and rounded; anything else is `fallback` (also clamped). */
export function boundedNumber(
  value: unknown,
  fallback: number,
  limits: NumberLimits,
): number {
  const number =
    typeof value === "number" && Number.isFinite(value) ? value : fallback;
  return Math.round(Math.min(limits.max, Math.max(limits.min, number)));
}

/** A saved font family key if it is one the select offers, else `fallback`. */
export function knownFontFamily(value: unknown, fallback: string): string {
  return typeof value === "string" &&
    (DECORATION_FONT_FAMILIES as readonly string[]).includes(value)
    ? value
    : fallback;
}

/**
 * Value for an `<input type="color">`, which only holds `#rrggbb`: `#rgb` is expanded, case is
 * folded, and anything else (`red`, a half-typed `#f`) yields `null` so the caller can keep the
 * picker on a real color instead of letting the browser reset it to black.
 */
export function toPickerHex(value: string): string | null {
  const trimmed = value.trim();
  if (/^#[0-9a-f]{6}$/i.test(trimmed)) return trimmed.toLowerCase();
  if (/^#[0-9a-f]{3}$/i.test(trimmed)) {
    const [r, g, b] = trimmed.slice(1).toLowerCase();
    return `#${r}${r}${g}${g}${b}${b}`;
  }
  return null;
}
