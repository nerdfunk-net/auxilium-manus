/** What a template draws besides the devices: row labels and dividers, or framed zones. */
import type { Annotation, AnnotationKind } from "../types/annotations";
import type { Point } from "../types/topology-map";
import { LINE_THICKNESS, newAnnotation } from "./annotations";
import { NODE_WIDTH } from "./geometry";

const MARGIN = 40;
const LABEL_ROOM = 120;
/** Left of the devices inside a zone: room for its title. */
const TITLE_ROOM = 200;
const GROUP_PADDING = 15;
/** Above the devices of a titled group, for the title. */
const GROUP_TITLE = 30;

export interface Band {
  label: string;
  top: number;
  bottom: number;
}

/** Devices of one template that belong together: where their boxes are. */
export interface Group {
  title: string;
  left: number;
  right: number;
  top: number;
  bottom: number;
}

export const mark = (
  id: string,
  kind: AnnotationKind,
  at: Point,
): Annotation => ({
  ...newAnnotation(kind, at, id),
  x: at.x,
  y: at.y,
  templated: true,
});

/** The row labels right of the map and the dashed lines between the rows. */
export function rowMarks(bands: Band[], lefts: number[]): Annotation[] {
  const left = Math.min(...lefts) - MARGIN;
  const right = Math.max(...lefts) + NODE_WIDTH + MARGIN;
  const labels = bands.map((band, i) => ({
    ...mark(`template-label-${i}`, "label", {
      x: right,
      y: (band.top + band.bottom) / 2 - 10,
    }),
    text: band.label,
  }));
  const dividers = bands.slice(1).map((band, i) => ({
    ...mark(`template-line-${i}`, "line", {
      x: left,
      y: (bands[i]!.bottom + band.top) / 2 - LINE_THICKNESS / 2,
    }),
    width: right + LABEL_ROOM - left,
    color: "purple" as const,
  }));
  return [...labels, ...dividers];
}

/** One titled frame around every zone, all equally wide. */
export function zoneMarks(bands: Band[], lefts: number[]): Annotation[] {
  const left = Math.min(...lefts) - TITLE_ROOM;
  const right = Math.max(...lefts) + NODE_WIDTH + MARGIN;
  return bands.map((band, i) => ({
    ...mark(`template-zone-${i}`, "box", { x: left, y: band.top }),
    width: right - left,
    height: band.bottom - band.top,
    text: band.label,
  }));
}

/** A dashed frame around each group. */
export function groupMarks(groups: Group[]): Annotation[] {
  return groups.map((group, i) => {
    const above = group.title ? GROUP_TITLE : GROUP_PADDING;
    return {
      ...mark(`template-group-${i}`, "box", {
        x: group.left - GROUP_PADDING,
        y: group.top - above,
      }),
      width: group.right - group.left + 2 * GROUP_PADDING,
      height: group.bottom - group.top + above + GROUP_PADDING,
      text: group.title,
      line: "dashed" as const,
    };
  });
}
