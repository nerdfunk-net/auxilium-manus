import { DEFAULT_NOTE_CONFIG, fontStackFor } from "../types/workflow-canvas";
import { boundedNumber, knownFontFamily, stringOr } from "./decoration-config";

/** Bounds of a note. A saved or imported config outside them is clamped wherever it is read. */
export const NOTE_LIMITS = {
  fontSize: { min: 8, max: 48 },
  width: { min: 80, max: 2000 },
  height: { min: 40, max: 2000 },
} as const;

export interface NoteConfig {
  text: string;
  font_size: number;
  font_family: string;
  color: string;
  background_color: string;
  width: number;
  height: number;
}

/**
 * The note config every reader uses (canvas node, config panel, canvas migration): unknown or
 * out-of-range values fall back to the default or are clamped, so a workflow saved or imported
 * with `font_size: 1e7` or `width: 1e21` cannot blow up the canvas, and an edit of another field
 * writes the clamped value back.
 */
export function normalizeNoteConfig(
  config: Record<string, unknown> | undefined,
): NoteConfig {
  const source = config ?? {};
  return {
    text: stringOr(source.text, DEFAULT_NOTE_CONFIG.text),
    font_size: boundedNumber(
      source.font_size,
      DEFAULT_NOTE_CONFIG.font_size,
      NOTE_LIMITS.fontSize,
    ),
    font_family: knownFontFamily(
      source.font_family,
      DEFAULT_NOTE_CONFIG.font_family,
    ),
    color: stringOr(source.color, DEFAULT_NOTE_CONFIG.color),
    background_color: stringOr(
      source.background_color,
      DEFAULT_NOTE_CONFIG.background_color,
    ),
    width: boundedNumber(
      source.width,
      DEFAULT_NOTE_CONFIG.width,
      NOTE_LIMITS.width,
    ),
    height: boundedNumber(
      source.height,
      DEFAULT_NOTE_CONFIG.height,
      NOTE_LIMITS.height,
    ),
  };
}

/** CSS font stack of a note (also guards against inherited keys such as `constructor`). */
export function noteFontStack(config: NoteConfig): string {
  return fontStackFor(config.font_family);
}
