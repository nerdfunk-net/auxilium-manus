import { describe, expect, it } from "vitest";

import type { Diagram, DiagramLink } from "../types/topology-map";
import { NODE_HEIGHT, NODE_WIDTH } from "./geometry";
import { applyTemplate, MAX_BLOCK_COLUMNS, TEMPLATES } from "./templates";

const [campus, datacenter, edge, highAvailability] = TEMPLATES;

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

describe("the campus template with a WAN edge", () => {
  const [diagram, functions] = map(
    {
      isp: "Unknown",
      r1: "WAN router",
      r2: "WAN router",
      fw1: "Firewall",
      fw2: "Firewall",
      c1: "Core",
      d1: "Distribution",
      a1: "Access",
      a2: "Access",
      web: "Server",
      mail: "Server",
      pc: "Unknown",
      phone: "Unknown",
      host: "Server",
    },
    [
      ["isp", "r1"],
      ["r1", "r2"],
      ["r1", "fw1"],
      ["r2", "fw2"],
      ["fw1", "c1"],
      ["fw2", "c1"],
      ["fw2", "web"],
      ["fw2", "mail"],
      ["c1", "d1"],
      ["d1", "a1"],
      ["d1", "a2"],
      ["a1", "pc"],
      ["a1", "host"],
      ["a2", "phone"],
    ],
  );
  const { positions, annotations } = applyTemplate(edge!, diagram, functions);
  const frames = annotations.filter((a) => a.kind === "box");
  const holds = (title: string, name: string) => {
    const frame = frames.find((f) => f.text === title)!;
    const { x, y } = positions[name]!;
    return (
      x >= frame.x &&
      y >= frame.y &&
      x + NODE_WIDTH <= frame.x + frame.width &&
      y + NODE_HEIGHT <= frame.y + frame.height
    );
  };

  it("is offered for campus and WAN", () => {
    expect(edge!.categories).toEqual(["campus", "wan"]);
  });

  it("stacks routers, firewalls and the three tiers, the provider on top", () => {
    const ys = ["isp", "r1", "fw1", "c1", "d1", "a1", "pc"].map(
      (name) => positions[name]!.y,
    );
    expect(ys).toEqual([...ys].sort((a, b) => a - b));
    expect(new Set(ys).size).toBe(ys.length);
  });

  it("frames each zone with its devices", () => {
    expect(holds("WAN / Edge", "r1")).toBe(true);
    expect(holds("WAN / Edge", "fw2")).toBe(true);
    expect(holds("WAN / Edge", "isp")).toBe(false);
    expect(holds("Core Layer", "c1")).toBe(true);
    expect(holds("Distribution Layer", "d1")).toBe(true);
    expect(holds("Access Layer", "a2")).toBe(true);
    expect(holds("Access Layer", "phone")).toBe(true);
    expect(annotations.filter((a) => a.kind === "line")).toEqual([]);
  });

  it("puts a firewall's servers in a DMZ beside it, others under their switch", () => {
    expect(positions.mail!.y).toBe(positions.fw1!.y);
    expect(positions.web!.x).toBeGreaterThan(positions.fw2!.x + NODE_WIDTH);
    expect(holds("DMZ", "web")).toBe(true);
    // One column, so that each link can be followed.
    expect(positions.web!.x).toBe(positions.mail!.x);
    expect(positions.web!.y).toBeGreaterThan(positions.mail!.y);
    expect(holds("WAN / Edge", "web")).toBe(true);
    expect(positions.host!.y).toBe(positions.pc!.y);
  });

  it("frames what hangs off each access switch", () => {
    const groups = frames.filter((f) => f.text === "");
    expect(groups).toHaveLength(2);
    expect(groups.every((f) => f.line === "dashed" && f.templated)).toBe(true);
  });
});

describe("the high availability campus", () => {
  const access = ["a1", "a2", "a3", "a4", "a5"];
  const [diagram, functions] = map(
    {
      c1: "Core",
      c2: "Core",
      d1: "Distribution",
      d2: "Distribution",
      e1: "Distribution",
      ...Object.fromEntries(access.map((a) => [a, "Access"])),
      b1: "Access",
      w: "Distribution",
      r1: "WAN router",
      isp: "Unknown",
      s: "Distribution",
      leaf: "Leaf",
      i: "Distribution",
      fw: "Firewall",
      lone: "Unknown",
    },
    [
      ["c1", "c2"],
      ["c1", "d1"],
      ["c2", "d2"],
      ["d1", "d2"],
      ...access.map((a): [string, string] => ["d1", a]),
      ["c1", "e1"],
      ["e1", "b1"],
      ["c1", "w"],
      ["w", "r1"],
      ["r1", "isp"],
      ["c2", "s"],
      ["s", "leaf"],
      ["c2", "i"],
      ["i", "fw"],
    ],
  );
  const { positions, annotations } = applyTemplate(
    highAvailability!,
    diagram,
    functions,
  );
  const at = (name: string) => positions[name]!;
  const titles = annotations.filter((a) => a.kind === "box").map((a) => a.text);

  it("is offered for campus only", () => {
    expect(highAvailability!.categories).toEqual(["campus"]);
  });

  it("puts the core between the user blocks and the service blocks", () => {
    expect(at("c1").y).toBe(at("c2").y);
    expect(at("a1").y).toBeLessThan(at("d1").y);
    expect(at("d1").y).toBeLessThan(at("c1").y);
    expect(at("c1").y).toBeLessThan(at("w").y);
    expect(at("w").y).toBeLessThan(at("r1").y);
    expect(at("r1").y).toBeLessThan(at("isp").y);
    expect(at("d1").y).toBe(at("e1").y);
    expect(at("w").y).toBe(at("i").y);
  });

  it("names the blocks and orders the services", () => {
    expect(titles).toEqual([
      "Distribution Block",
      "Distribution Block",
      "WAN",
      "Data Center",
      "Internet",
    ]);
    expect(at("w").x).toBeLessThan(at("s").x);
    expect(at("s").x).toBeLessThan(at("i").x);
    expect(annotations.some((a) => a.text === "Layer 3 Core")).toBe(true);
  });

  it("wraps away from the core and never overlaps", () => {
    expect(at("a5").y).toBeLessThan(at("a1").y);
    const places = Object.values(positions);
    for (const [index, p] of places.entries()) {
      for (const q of places.slice(index + 1)) {
        expect(
          Math.abs(p.x - q.x) >= NODE_WIDTH ||
            Math.abs(p.y - q.y) >= NODE_HEIGHT,
        ).toBe(true);
      }
    }
  });

  it("leaves what is not connected to the core below, unframed", () => {
    const others = Object.keys(positions).filter((name) => name !== "lone");
    expect(others.every((name) => at(name).y < at("lone").y)).toBe(true);
  });
});

describe("campus with WAN edge, devices outside the zones", () => {
  it.each([
    ["the firewall first", ["fw", "r1", "isp"]],
    ["the router first", ["r1", "fw", "isp"]],
  ])("puts the provider on top with %s", (_case, order) => {
    const kinds: Record<string, string> = {
      fw: "Firewall",
      r1: "WAN router",
      isp: "Unknown",
    };
    const [diagram, functions] = map(
      Object.fromEntries(order.map((name) => [name, kinds[name]!])),
      [
        ["r1", "fw"],
        ["fw", "isp"],
        ["r1", "isp"],
      ],
    );

    const { positions } = applyTemplate(edge!, diagram, functions);

    expect(positions.isp!.y).toBeLessThan(positions.r1!.y);
    expect(positions.r1!.y).toBeLessThan(positions.fw!.y);
  });

  const [diagram, functions] = map(
    {
      fw: "Firewall",
      c1: "Core",
      d1: "Distribution",
      a1: "Access",
      onFw: "AP",
      behind: "Unknown",
      onCore: "Unknown",
      both: "Unknown",
    },
    [
      ["fw", "c1"],
      ["c1", "d1"],
      ["d1", "a1"],
      ["fw", "onFw"],
      ["onFw", "behind"],
      ["c1", "onCore"],
      ["c1", "both"],
      ["a1", "both"],
    ],
  );
  const { positions } = applyTemplate(edge!, diagram, functions);

  it("keeps a device in its neighbour's zone, beside the tier", () => {
    for (const [name, anchor] of [
      ["onfw", "fw"],
      ["behind", "fw"],
      ["oncore", "c1"],
    ] as const) {
      expect(positions[name]!.y).toBeGreaterThanOrEqual(positions[anchor]!.y);
      expect(positions[name]!.x).toBeGreaterThan(
        positions[anchor]!.x + NODE_WIDTH,
      );
    }
    expect(positions.behind!.y).toBeLessThan(positions.c1!.y);
    expect(positions.oncore!.y).toBeLessThan(positions.d1!.y);
  });

  it("hangs what an access switch has below it, wherever else it is linked", () => {
    expect(positions.both!.y).toBeGreaterThan(positions.a1!.y);
  });
});

describe("high availability campus, Access between core and distribution", () => {
  it("puts what is cabled to the core nearest to it", () => {
    const [diagram, functions] = map(
      { c: "Core", a1: "Access", d1: "Distribution", a2: "Access" },
      [
        ["c", "a1"],
        ["a1", "d1"],
        ["d1", "a2"],
      ],
    );

    const { positions } = applyTemplate(highAvailability!, diagram, functions);

    expect(positions.a1!.y).toBeGreaterThan(positions.d1!.y);
    expect(positions.d1!.y).toBeGreaterThan(positions.a2!.y);
  });

  it("keeps a distribution pair level when only one of them reaches the core", () => {
    const [diagram, functions] = map(
      { c: "Core", d1: "Distribution", d2: "Distribution" },
      [
        ["c", "d1"],
        ["d1", "d2"],
      ],
    );

    const { positions } = applyTemplate(highAvailability!, diagram, functions);

    expect(positions.d1!.y).toBe(positions.d2!.y);
  });
});
