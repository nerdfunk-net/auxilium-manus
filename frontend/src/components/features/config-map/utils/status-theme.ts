/** The classic markmap look, with interfaces colored by their configured status. */
import type { MarkmapNode, Primitive, Theme } from "@markmap/core";
import { createClassicTheme } from "@markmap/render";

import { STATUS_COLORS } from "./status-colors";

/** No green or red here: those two mean interface status. */
const BRANCH_COLORS = ["#1f77b4", "#ff7f0e", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#7f7f7f"];

const BRANCH = /^var\(--mm-branch-\d+\)$/;

function recolor(primitives: Primitive[], node: MarkmapNode): Primitive[] {
  const status = node.data.status;
  if (status !== "up" && status !== "down") return primitives;
  const color = `var(--mm-status-${status})`;
  return primitives.map((primitive) => {
    const next = { ...primitive } as Primitive & { stroke?: string; fill?: string };
    if (typeof next.stroke === "string" && BRANCH.test(next.stroke)) next.stroke = color;
    if (typeof next.fill === "string" && BRANCH.test(next.fill)) next.fill = color;
    return next;
  });
}

export function createStatusTheme(): Theme {
  const base = createClassicTheme({ color: BRANCH_COLORS });
  return {
    ...base,
    tokens: {
      ...base.tokens,
      "mm-status-up": STATUS_COLORS.up,
      "mm-status-down": STATUS_COLORS.down,
    },
    node: {
      ...base.node,
      render: (node, box, ctx) => recolor(base.node.render(node, box, ctx), node),
    },
    edge: { render: (from, to, ctx) => recolor(base.edge.render(from, to, ctx), ctx.target) },
  };
}
