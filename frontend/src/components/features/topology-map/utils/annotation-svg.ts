/** Labels, lines and frames in the SVG file, drawn as on the canvas. */
import type { Annotation } from "../types/annotations";
import { FONT_SIZE, isVertical } from "./annotations";
import { DASHES, PALETTE } from "./colors";

export function annotationSvg(
  annotation: Annotation,
  escape: (text: string) => string,
): string {
  const { x, y, width, height, kind, text, size, color, line } = annotation;
  const { ink } = PALETTE[color];
  const font = FONT_SIZE[size];
  const words = (left: number, top: number) =>
    text
      ? `<text x="${left}" y="${top}" font-size="${font}" font-weight="600" dominant-baseline="middle" fill="${ink}">${escape(text)}</text>`
      : "";
  if (kind === "label") return words(x, y + font * 0.7);
  const dashes = DASHES[line] ? ` stroke-dasharray="${DASHES[line]}"` : "";
  const stroke = `fill="none" stroke="${ink}" stroke-width="2"${dashes}`;
  if (kind === "box") {
    return (
      `<rect x="${x}" y="${y}" width="${width}" height="${height}" rx="8" ${stroke}/>` +
      words(x + 10, y + font)
    );
  }
  const path = isVertical(annotation)
    ? `M ${x + width / 2} ${y} V ${y + height}`
    : `M ${x} ${y + height / 2} H ${x + width}`;
  return `<path d="${path}" ${stroke}/>`;
}
