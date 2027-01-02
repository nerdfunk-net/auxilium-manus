import { describe, expect, it } from "vitest";

import type { Diagram, DiagramLink } from "../types/topology-map";
import { NODE_HEIGHT, NODE_WIDTH } from "./geometry";
import { applyTemplate, MAX_BLOCK_COLUMNS, TEMPLATES } from "./templates";

const [campus, datacenter] = TEMPLATES;

/** A map of `name: function` devices with links between names. */
function map(
  functions: Record<string, string>,
  links: [string, string][],
): [Diagram, Record<string, string>] {
  const names = Object.keys(functions);
  const id = (name: string) => `n${names.indexOf(name) + 1}`;
  return [
    {
      nodes: names.map((name) => ({
        id: id(name),
        name,
        added: true,
        in_inventory: true,
      })),
      links: links.map(
        ([a, b]) => ({ a_id: id(a), a, b_id: id(b), b }) as DiagramLink,
      ),
      omitted_nodes: 0,
      omitted_links: 0,
    },
    functions,
  ];
}

describe("applyTemplate", () => {
  it("puts core over distribution over access", () => {
    const [diagram, functions] = map(
      {
        a2: "Access",
        a1: "Access",
        d1: "Distribution",
        d2: "Distribution",
        c1: "Core",
        c2: "Core",
      },
      [
        ["c1", "d1"],
        ["c2", "d2"],
        ["d1", "d2"],
        ["d1", "a1"],
        ["d2", "a1"],
        ["d1", "a2"],
        ["d2", "a2"],
      ],
    );

    const { positions, annotations } = applyTemplate(
      campus!,
      diagram,
      functions,
    );

    expect(positions.c1!.y).toBeLessThan(positions.d1!.y);
    expect(positions.d1!.y).toBe(positions.d2!.y);
    expect(positions.d1!.y).toBeLessThan(positions.a1!.y);
    expect(positions.a1!.x).toBeLessThan(positions.a2!.x);
    // Each row is centred on the others.
    const middle = (a: string, b: string) =>
      (positions[a]!.x + positions[b]!.x + NODE_WIDTH) / 2;
    expect(middle("a1", "a2")).toBeCloseTo(middle("d1", "d2"));
    expect(
      annotations.filter((a) => a.kind === "label").map((a) => a.text),
    ).toEqual(["Core", "Distribution", "Access"]);
    // A dashed line between every two rows, between the devices of both.
    const lines = annotations.filter((a) => a.kind === "line");
    expect(lines).toHaveLength(2);
    expect(lines[0]!.y).toBeGreaterThan(positions.c1!.y + NODE_HEIGHT);
    expect(lines[0]!.y).toBeLessThan(positions.d1!.y);
  });

  it("puts what hangs off a leaf below it, whatever it is", () => {
    const [diagram, functions] = map(
      {
        s1: "Spine",
        l1: "Leaf",
        l2: "Border",
        fw: "Firewall",
        host: "Unknown",
        both: "Server",
      },
      [
        ["s1", "l1"],
        ["s1", "l2"],
        ["l1", "fw"],
        ["l2", "host"],
        ["l1", "both"],
        ["l2", "both"],
      ],
    );

    const { positions, annotations } = applyTemplate(
      datacenter!,
      diagram,
      functions,
    );

    expect(positions.l1!.y).toBe(positions.l2!.y);
    for (const name of ["fw", "host", "both"]) {
      expect(positions[name]!.y).toBeGreaterThan(positions.l1!.y);
    }
    expect(positions.fw!.x).toBeLessThan(positions.both!.x);
    expect(positions.both!.x).toBeLessThan(positions.host!.x);
    expect(
      annotations.filter((a) => a.kind === "label").map((a) => a.text),
    ).toEqual(["Spine", "Leaf"]);
  });

  it("puts a WAN router above the core it hangs off on a campus", () => {
    const [diagram, functions] = map(
      { c1: "Core", wan: "WAN router", lone: "Unknown", d1: "Distribution" },
      [
        ["wan", "c1"],
        ["c1", "d1"],
      ],
    );

    const { positions } = applyTemplate(campus!, diagram, functions);

    expect(positions.wan!.y).toBeLessThan(positions.c1!.y);
    // Nothing leads to it: it goes to the bottom.
    expect(positions.lone!.y).toBeGreaterThan(positions.d1!.y);
  });

  it("wraps many switches of one pair into a block without overlap", () => {
    const access = Array.from({ length: 14 }, (_, i) => `a${i + 1}`);
    const [diagram, functions] = map(
      {
        d1: "Distribution",
        ...Object.fromEntries(access.map((a) => [a, "Access"])),
      },
      access.map((a) => ["d1", a]),
    );

    const { positions } = applyTemplate(campus!, diagram, functions);

    const places = access.map((a) => positions[a]!);
    expect(new Set(places.map((p) => p.x)).size).toBe(MAX_BLOCK_COLUMNS);
    expect(new Set(places.map((p) => p.y)).size).toBe(3);
    for (const [i, p] of places.entries()) {
      for (const q of places.slice(i + 1)) {
        expect(
          Math.abs(p.x - q.x) >= NODE_WIDTH ||
            Math.abs(p.y - q.y) >= NODE_HEIGHT,
        ).toBe(true);
      }
    }
    // Numbered devices keep their order: a2 before a10.
    expect(positions.a2!.x).toBeLessThan(positions.a3!.x);
    expect(positions.a2!.y).toBeLessThan(positions.a10!.y);
  });
});
