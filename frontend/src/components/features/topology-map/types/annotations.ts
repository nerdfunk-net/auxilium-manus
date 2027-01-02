/** Free labels, lines and frames on a map (backend `models/topology_maps.py::SavedAnnotation`). */
import type { MapColor } from "./styles";

export type AnnotationKind = "label" | "line" | "box";
export type AnnotationSize = "small" | "medium" | "large";

export interface Annotation {
  id: string;
  kind: AnnotationKind;
  /** Top-left corner, in the coordinates of the map. */
  x: number;
  y: number;
  /** Zero for a label. The box around a line (`utils/line.ts`). */
  width: number;
  height: number;
  /** The words of a label, or the title of a frame. */
  text: string;
  color: MapColor;
  size: AnnotationSize;
  line: "solid" | "dashed";
  /** A slanted line that goes up from left to right. */
  rising: boolean;
  /** Made by a layout template, which replaces it when applied again. */
  templated: boolean;
}

export type AnnotationPatch = Partial<Omit<Annotation, "id" | "kind">>;

export const MAX_ANNOTATIONS = 200;
