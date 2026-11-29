import { DEFAULT_LABEL_CONFIG } from "../types/workflow-canvas";
import { boundedNumber, knownFontFamily, stringOr } from "./decoration-config";

/** Bounds of a label. A saved or imported config outside them is clamped wherever it is read. */
export const LABEL_LIMITS = {
  fontSize: { min: 8, max: 96 },
  width: { min: 40, max: 2000 },
  height: { min: 24, max: 2000 },
} as const;

export interface LabelConfig {
  text: string;
  font_size: number;
  font_family: string;
  bold: boolean;
  color: string;
  width: number;
  height: number;
}

/**
 * The label config every reader uses (canvas node, config panel, canvas migration): unknown or
 * out-of-range values fall back to the default or are clamped, so a workflow saved or imported
 * with `font_size: 1e7` or `width: 1e21` cannot blow up the canvas, and an edit of another field
 * writes the clamped value back.
 */
export function normalizeLabelConfig(
  config: Record<string, unknown> | undefined,
): LabelConfig {
  const source = config ?? {};
  return {
    text: stringOr(source.text, DEFAULT_LABEL_CONFIG.text),
    font_size: boundedNumber(
      source.font_size,
      DEFAULT_LABEL_CONFIG.font_size,
      LABEL_LIMITS.fontSize,
    ),
    font_family: knownFontFamily(
      source.font_family,
      DEFAULT_LABEL_CONFIG.font_family,
    ),
    bold:
      typeof source.bold === "boolean"
        ? source.bold
        : DEFAULT_LABEL_CONFIG.bold,
    color: stringOr(source.color, DEFAULT_LABEL_CONFIG.color),
    width: boundedNumber(
      source.width,
      DEFAULT_LABEL_CONFIG.width,
      LABEL_LIMITS.width,
    ),
    height: boundedNumber(
      source.height,
      DEFAULT_LABEL_CONFIG.height,
      LABEL_LIMITS.height,
    ),
  };
}
