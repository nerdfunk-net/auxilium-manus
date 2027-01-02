import { describe, expect, it } from "vitest";

import type { Diagram } from "../types/topology-map";
import { newAnnotation } from "./annotations";
import { toSvg } from "./export-svg";
import { resolveLinkStyles } from "./link-style";
import { setLinkStyles } from "./link-identity";

const link = (a: string, b: string, port: string) => ({
  a,
  a_id: a,
  a_port: port,
  a_label: port,
  b,
  b_id: b,
  b_port: port,
  b_label: port,
  via: ["cdp" as const],
});

const DIAGRAM: Diagram = {
  nodes: ["R1", "SW1", "SW2"].map((name) => ({
    id: name,
    name,
    added: true,
    in_inventory: true,
  })),
  links: [link("R1", "SW1", "e1"), link("R1", "SW2", "e2")],
  omitted_nodes: 0,
  omitted_links: 0,
};

const OPTIONS = { direction: "LR" } as const;

describe("toSvg", () => {
  it("frames a map of items only around the items", () => {
    const empty = { ...DIAGRAM, nodes: [], links: [] };
    const box = {
      ...newAnnotation("box", { x: 1160, y: 1100 }, "a"),
    };

    const svg = toSvg(empty, {}, OPTIONS, {
      links: [],
      nodes: {},
      annotations: [box],
    });

    const [left, top, width] = svg
      .match(/viewBox="([^"]+)"/)![1]!
      .split(" ")
      .map(Number);
    expect(left).toBeGreaterThan(900);
    expect(top).toBeGreaterThan(900);
    expect(width).toBeLessThan(420);
  });

  it("draws each link and device with its own line and color", () => {
    const saved = setLinkStyles([], DIAGRAM.links, [1], {
      color: "red",
      line: "dashed",
    });

    const svg = toSvg(DIAGRAM, {}, OPTIONS, {
      links: resolveLinkStyles(DIAGRAM.links, saved),
      nodes: { sw1: { color: "blue" } },
    });
    const paths = svg.match(/<path [^>]*>/g)!;

    expect(paths[0]).toContain('stroke="#1f2937"');
    expect(paths[0]).not.toContain("stroke-dasharray");
    expect(paths[1]).toContain('stroke="#dc2626"');
    expect(paths[1]).toContain('stroke-dasharray="8 6"');
    expect(svg).toMatch(/<rect class="label"[^>]*stroke="#dc2626"/);
    expect(svg).toContain('fill="#dbeafe" stroke="#2563eb"');
  });
});
