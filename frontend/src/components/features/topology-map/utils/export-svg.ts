import type { Annotation } from "../types/annotations";
import type { NodeStyle, ResolvedLinkStyle } from "../types/styles";
import type { Diagram, Positions } from "../types/topology-map";
import { annotationSvg } from "./annotation-svg";
import { extent } from "./annotations";
import { DASHES, PALETTE } from "./colors";
import {
  type LinkOptions,
  linkShapes,
  NODE_HEIGHT,
  NODE_WIDTH,
} from "./geometry";
import { labelSize, ROW_HEIGHT } from "./labels";
import { nodeKeys } from "./layout";

const PADDING = 40;
const INK = PALETTE.default.ink;

const escape = (text: string) =>
  text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

function text(x: number, y: number, size: number, value: string): string {
  return `<text x="${x}" y="${y}" font-size="${size}" text-anchor="middle" dominant-baseline="middle" fill="${INK}">${escape(value)}</text>`;
}

/** The map as it is arranged now, as a file that needs nothing from the app. */
function boxed(
  x: number,
  y: number,
  angle: number,
  value: string,
  ink: string,
): string {
  const { width, height } = labelSize(value);
  return (
    `<g transform="rotate(${angle} ${x} ${y})">` +
    `<rect class="label" x="${x - width / 2}" y="${y - height / 2}" width="${width}" height="${height}" rx="8" fill="#ffffff" stroke="${ink}"/>` +
    value
      .split("\n")
      .map((row, i, rows) =>
        text(x, y + (i - (rows.length - 1) / 2) * ROW_HEIGHT, 12, row),
      )
      .join("") +
    "</g>"
  );
}

/** The styles as resolved: links in the diagram's order, devices by name in lower case. */
export interface Looks {
  links: ResolvedLinkStyle[];
  nodes: Record<string, NodeStyle>;
  annotations?: Annotation[];
}

export function toSvg(
  diagram: Diagram,
  positions: Positions,
  options: Omit<LinkOptions, "looks">,
  looks: Looks,
): string {
  const keys = nodeKeys(diagram);
  const place = (id: string) => positions[keys.get(id)!] ?? { x: 0, y: 0 };
  const corners = new Map(
    diagram.nodes.map((node) => [node.id, place(node.id)]),
  );
  const shapes = linkShapes(diagram.links, corners, {
    ...options,
    looks: looks.links,
  });
  const inks = looks.links.map((look) => PALETTE[look.color].ink);
  const lines = looks.links.map((look, index) => {
    const dashes = DASHES[look.line]
      ? ` stroke-dasharray="${DASHES[look.line]}"`
      : "";
    return `<path d="${shapes[index]!.path}" fill="none" stroke="${inks[index]}" stroke-width="2"${dashes}/>`;
  });
  // After all lines, so that no line runs through a label.
  const labels = shapes.flatMap((shape, index) =>
    shape.labels.map((label) =>
      boxed(label.at.x, label.at.y, label.angle, label.text, inks[index]!),
    ),
  );
  const nodes = diagram.nodes.map((node) => {
    const { x, y } = place(node.id);
    const dashed = node.added ? "" : ' stroke-dasharray="5 4"';
    const { ink, fill } =
      PALETTE[looks.nodes[node.name.toLowerCase()]?.color ?? "default"];
    return (
      `<rect x="${x}" y="${y}" width="${NODE_WIDTH}" height="${NODE_HEIGHT}" rx="6" fill="${fill}" stroke="${ink}"${dashed}/>` +
      text(x + NODE_WIDTH / 2, y + NODE_HEIGHT / 2, 13, node.name)
    );
  });
  const annotations = looks.annotations ?? [];
  const drawn = (kind: Annotation["kind"]) =>
    annotations
      .filter((a) => a.kind === kind)
      .map((a) => annotationSvg(a, escape))
      .join("");
  const marks = annotations.map(extent);
  const all = diagram.nodes.map((node) => place(node.id));
  const boxes = [
    ...all.map((p) => ({ ...p, width: NODE_WIDTH, height: NODE_HEIGHT })),
    ...marks,
  ];
  // A map of items only may lie far from the origin, where devices start.
  const origin = all.length > 0 || boxes.length === 0 ? [0] : [];
  const left = Math.min(...origin, ...boxes.map((b) => b.x)) - PADDING;
  const top = Math.min(...origin, ...boxes.map((b) => b.y)) - PADDING;
  const width =
    Math.max(...origin, ...boxes.map((b) => b.x + b.width)) + PADDING - left;
  const height =
    Math.max(...origin, ...boxes.map((b) => b.y + b.height)) + PADDING - top;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="${left} ${top} ${width} ${height}" font-family="sans-serif"><rect x="${left}" y="${top}" width="${width}" height="${height}" fill="#ffffff"/>${drawn("box")}${drawn("line")}${lines.join("")}${labels.join("")}${nodes.join("")}${drawn("label")}</svg>`;
}
