/** The one palette of the map, used on screen and in the SVG file. */
import type {
  LabelCount,
  LabelDirection,
  LineStyle,
  MapColor,
  ResolvedLinkStyle,
} from "../types/styles";

export const PALETTE: Record<
  MapColor,
  { label: string; ink: string; fill: string }
> = {
  default: { label: "Dark", ink: "#1f2937", fill: "#ffffff" },
  gray: { label: "Gray", ink: "#6b7280", fill: "#f3f4f6" },
  red: { label: "Red", ink: "#dc2626", fill: "#fee2e2" },
  orange: { label: "Orange", ink: "#ea580c", fill: "#ffedd5" },
  yellow: { label: "Yellow", ink: "#ca8a04", fill: "#fef9c3" },
  green: { label: "Green", ink: "#16a34a", fill: "#dcfce7" },
  blue: { label: "Blue", ink: "#2563eb", fill: "#dbeafe" },
  purple: { label: "Purple", ink: "#9333ea", fill: "#f3e8ff" },
};

export const DASHES: Record<ResolvedLinkStyle["line"], string | undefined> = {
  solid: undefined,
  dashed: "8 6",
  dotted: "2 4",
};

export const LINES: { value: LineStyle; label: string }[] = [
  { value: "solid", label: "Solid" },
  { value: "dashed", label: "Dashed" },
];

/** On screen the default follows the app's theme. */
export const screenInk = (color: MapColor) =>
  color === "default" ? "var(--color-foreground)" : PALETTE[color].ink;

export const LABEL_COUNTS: { value: LabelCount; label: string }[] = [
  { value: "none", label: "None" },
  { value: "one", label: "One" },
  { value: "two", label: "Two" },
];

export const LABEL_DIRECTIONS: { value: LabelDirection; label: string }[] = [
  { value: "level", label: "Level" },
  { value: "along", label: "Along the line" },
];
