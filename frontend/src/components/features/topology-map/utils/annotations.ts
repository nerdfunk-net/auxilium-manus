import type { Annotation, AnnotationKind } from "../types/annotations";
import type { Point } from "../types/topology-map";

/** The side of a line's box across it: what can be grabbed. */
export const LINE_THICKNESS = 12;
export const MIN_LENGTH = 40;
export const FONT_SIZE = { small: 12, medium: 14, large: 20 } as const;

const SHAPES: Record<AnnotationKind, { width: number; height: number }> = {
  label: { width: 0, height: 0 },
  line: { width: 300, height: LINE_THICKNESS },
  box: { width: 320, height: 200 },
};

/** A new one of `kind`, its middle at `center`. */
export function newAnnotation(
  kind: AnnotationKind,
  center: Point,
  id: string,
): Annotation {
  const { width, height } = SHAPES[kind];
  return {
    id,
    kind,
    x: Math.round(center.x - width / 2),
    y: Math.round(center.y - height / 2),
    width,
    height,
    text: kind === "label" ? "Label" : "",
    color: "default",
    size: "medium",
    line: kind === "line" ? "dashed" : "solid",
    templated: false,
  };
}

export const isVertical = (line: Annotation) => line.height > line.width;

/** About how much room a label takes; only the browser knows exactly. */
export const textWidth = (annotation: Annotation) =>
  annotation.text.length * FONT_SIZE[annotation.size] * 0.6;

/** The room an annotation takes, for the bounds of the SVG file. */
export function extent(annotation: Annotation) {
  const { x, y, width, height, kind, size } = annotation;
  return kind === "label"
    ? {
        x,
        y,
        width: textWidth(annotation),
        height: FONT_SIZE[size] * 1.4,
      }
    : { x, y, width, height };
}
