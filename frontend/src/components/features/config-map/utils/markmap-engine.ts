/** Everything that imports markmap, so the page loads it only when a map is shown. */
import type { ContentPlugin, MarkmapNode } from "@markmap/core";
import {
  defaultContentPlugins,
  noteContent,
  themeTokens,
  toSVGString,
} from "@markmap/render";
import { Markmap } from "@markmap/view";

import { inlineSvgColors } from "./export-svg";
import { createStatusTheme } from "./status-theme";

const ICON_WIDTH = 10;
const ICON_HEIGHT = 12;
const HIT_SIZE = 20;

/** A small page icon in place of markmap's dot; clicking it opens the section window. */
const sectionIcon: ContentPlugin = {
  name: "notes",
  transform: noteContent.transform,
  atoms: {
    noteMarker: {
      measure: (_inline, style) => ({
        width: ICON_WIDTH + 6,
        height: ICON_HEIGHT,
        baseline: ICON_HEIGHT / 2 + style.font.size * 0.3,
      }),
      render: (_inline, box) => {
        const x = box.x + box.width - ICON_WIDTH;
        const y = box.y;
        const stroke = "var(--mm-note-dot)";
        return [
          {
            kind: "path",
            d: `M${x},${y}H${x + ICON_WIDTH - 3}L${x + ICON_WIDTH},${y + 3}V${y + ICON_HEIGHT}H${x}Z`,
            stroke,
            strokeWidth: 1.2,
            fill: "none",
          },
          {
            kind: "path",
            d: `M${x + 2.5},${y + 5}H${x + 7.5}M${x + 2.5},${y + 8}H${x + 7.5}`,
            stroke,
            strokeWidth: 1,
          },
          {
            kind: "hit",
            action: "notes",
            rect: {
              x: x + ICON_WIDTH / 2 - HIT_SIZE / 2,
              y: y + ICON_HEIGHT / 2 - HIT_SIZE / 2,
              width: HIT_SIZE,
              height: HIT_SIZE,
            },
          },
        ];
      },
    },
  },
};

export interface MapController {
  update: (root: MarkmapNode, folded: readonly string[]) => void;
  folded: () => string[];
  expandAll: () => void;
  collapseAll: (folded: readonly string[]) => void;
  zoomIn: () => void;
  zoomOut: () => void;
  fit: () => void;
  toSvg: () => string;
  destroy: () => void;
}

export function createMap(svg: SVGSVGElement): MapController {
  const map = Markmap.create(svg, undefined, {
    theme: createStatusTheme(),
    plugins: defaultContentPlugins.map((plugin) =>
      plugin === noteContent ? sectionIcon : plugin,
    ),
    wrapWidth: 360,
    highlight: false,
    duration: 160,
  });
  return {
    update: (root, folded) => {
      map.closeNotes();
      map.setTree(root);
      map.setFoldedIds(folded, { animate: false });
      map.fit();
    },
    folded: () => [...map.foldedIds],
    expandAll: () => map.expandAll(),
    collapseAll: (folded) => {
      map.setFoldedIds(folded);
      map.fit();
    },
    zoomIn: () => map.zoomIn(),
    zoomOut: () => map.zoomOut(),
    fit: () => map.fit(),
    toSvg: () => {
      const result = map.result;
      if (!result) return "";
      return inlineSvgColors(
        toSVGString(result, { background: true, padding: 24 }),
        themeTokens(result.theme),
      );
    },
    destroy: () => map.destroy(),
  };
}
