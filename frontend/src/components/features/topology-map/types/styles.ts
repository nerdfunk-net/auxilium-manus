/** How links and devices look. Plain data, so it can be saved with a map later. */
import type { EdgeStyle } from "@/components/shared/flow-edges/edge-style";

export const MAP_COLORS = [
  "default",
  "gray",
  "red",
  "orange",
  "yellow",
  "green",
  "blue",
  "purple",
] as const;

export type MapColor = (typeof MAP_COLORS)[number];

/** One label in the middle of the link, or one at each end. */
export type LabelCount = "none" | "one" | "two";

export type LabelDirection = "level" | "along";

export type LineStyle = "solid" | "dashed";

/** How a link looks before a rule or the user says otherwise. */
export interface LinkDefaults {
  labels: LabelCount;
  direction: LabelDirection;
  line: LineStyle;
  color: MapColor;
  shape: EdgeStyle;
}

/** What the user set on one link; everything left out follows the layers below. */
export interface LinkStyle {
  labels?: LabelCount;
  line?: LineStyle;
  color?: MapColor;
  shape?: EdgeStyle;
  /** Of the one label in the middle. */
  direction?: LabelDirection;
  /** Of the label at each end, by the end's name: `a` and `b` can swap between answers. */
  endDirections?: Record<string, LabelDirection>;
}

export interface NodeStyle {
  color?: MapColor;
}

/** One end of a link, in lower case. */
export interface LinkEnd {
  device: string;
  port: string;
}

/** What tells one link from another across answers of the server. */
export interface LinkRef {
  ends: [LinkEnd, LinkEnd];
  /** Among the links of the same two devices that have no port name at all. */
  ordinal: number;
}

export interface SavedLinkStyle {
  ref: LinkRef;
  style: LinkStyle;
}

export interface ResolvedLinkStyle {
  labels: LabelCount;
  /** `dotted` marks a link added by hand until the user picks a line. */
  line: LineStyle | "dotted";
  color: MapColor;
  shape: EdgeStyle;
  direction: LabelDirection;
  aDirection: LabelDirection;
  bDirection: LabelDirection;
}
