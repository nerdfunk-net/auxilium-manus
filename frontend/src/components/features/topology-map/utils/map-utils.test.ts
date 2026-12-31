// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import type { LabelCount } from "../types/styles";
import type { Diagram, DiagramLink } from "../types/topology-map";
import { toSvg } from "./export-svg";
import {
  type LabelLook,
  linkShapes,
  NODE_HEIGHT,
  NODE_WIDTH,
} from "./geometry";
import { labelSize } from "./labels";
import { arrange, keepPlaces, nodeKeys } from "./layout";
import { pathLength, pathPoints, pointAt } from "./path-points";
import { resolveLinkStyles } from "./link-style";

const link = (
  a: string,
  b: string,
  extra: Partial<DiagramLink> = {},
): DiagramLink => ({
  a_id: a,
  a,
  a_port: "GigabitEthernet0/1",
  a_label: "Gi0/1",
  b_id: b,
  b,
  b_port: "",
  b_label: "",
  via: ["cdp"],
  ...extra,
});

const looks = (
  count: number,
  labels: LabelCount = "one",
  own: Partial<LabelLook> = {},
) =>
  Array.from({ length: count }, (): LabelLook => ({
    labels,
    shape: "smoothstep",
    direction: "level",
    aDirection: "level",
    bDirection: "level",
    ...own,
  }));

const diagram = (names: string[], links: DiagramLink[]): Diagram => ({
  nodes: names.map((name, index) => ({
    id: `n${index + 1}`,
    name,
    added: index === 0,
    in_inventory: true,
  })),
  links,
  omitted_nodes: 0,
  omitted_links: 0,
});

describe("layout", () => {
  it("keys a device by its name, so it keeps its place when its id changes", () => {
    expect([...nodeKeys(diagram(["R1", "sw", "SW"], [])).values()]).toEqual([
      "r1",
      "sw",
      "sw n3",
    ]);
  });

  it("arranges the devices without overlap, along the chosen direction", async () => {
    const map = diagram(
      ["r1", "r2", "r3"],
      [link("n1", "n2"), link("n2", "n3")],
    );

    const across = await arrange(map, "LR");
    const down = await arrange(map, "TD");

    expect(across.r2!.x - across.r1!.x).toBeGreaterThan(NODE_WIDTH);
    expect(down.r2!.y - down.r1!.y).toBeGreaterThan(NODE_HEIGHT);
  });

  it("leaves arranged devices alone and puts a new one beside its neighbour", () => {
    const map = diagram(
      ["r1", "r2", "r3"],
      [link("n1", "n2"), link("n1", "n3")],
    );
    const kept = { r1: { x: 500, y: 500 } };

    const placed = keepPlaces(kept, map, {});

    expect(placed.r1).toEqual({ x: 500, y: 500 });
    expect(placed.r2!.y).toBe(500);
    expect(placed.r3!.x).toBe(placed.r2!.x);
    expect(placed.r3!.y - placed.r2!.y).toBeGreaterThanOrEqual(NODE_HEIGHT);
  });
});

describe("linkShapes", () => {
  const corners = new Map([
    ["n1", { x: 0, y: 0 }],
    ["n2", { x: 400, y: 0 }],
  ]);
  const straight = {
    direction: "LR",
    looks: looks(2, "two", { shape: "straight" }),
  } as const;

  it("joins the sides that face each other", () => {
    const [shape] = linkShapes([link("n1", "n2")], corners, straight);

    expect(shape!.path).toBe(
      `M ${NODE_WIDTH} ${NODE_HEIGHT / 2} L 400 ${NODE_HEIGHT / 2}`,
    );
  });

  it("keeps parallel links apart, whichever way they were reported", () => {
    const [first, second] = linkShapes(
      [link("n1", "n2"), link("n2", "n1")],
      corners,
      straight,
    );

    expect(first!.labels[0]!.at.y).not.toBeCloseTo(second!.labels[0]!.at.y);
  });

  it.each(["bezier", "step", "smoothstep", "smart"] as const)(
    "draws the %s style",
    (style) => {
      const [shape] = linkShapes([link("n1", "n2")], corners, {
        direction: "LR",
        looks: looks(1, "one", { shape: style }),
      });

      expect(shape!.path).toMatch(/^M/);
      expect(shape!.path).not.toContain("NaN");
    },
  );
});

describe("one label per link", () => {
  const corners = new Map([
    ["n1", { x: 400, y: 0 }],
    ["n2", { x: 0, y: 0 }],
  ]);
  const options = { direction: "LR", looks: looks(2) } as const;
  const both = link("n1", "n2", { a_label: "Eth0/2", b_label: "Eth0/0" });

  it("names the port of the left device first", () => {
    const [shape] = linkShapes([both], corners, options);

    expect(shape!.labels.map((label) => label.text)).toEqual([
      "Eth0/0 - Eth0/2",
    ]);
  });

  it("does not put two labels on each other", () => {
    const [first, second] = linkShapes([both, both], corners, options);
    const [a, b] = [first!.labels[0]!, second!.labels[0]!];
    const size = labelSize(a.text);

    expect(
      Math.abs(a.at.x - b.at.x) >= size.width ||
        Math.abs(a.at.y - b.at.y) >= size.height,
    ).toBe(true);
  });

  it("has no label for a link without port names", () => {
    const bare = link("n1", "n2", { a_label: "", b_label: "" });

    expect(linkShapes([bare], corners, options)[0]!.labels).toEqual([]);
  });

  it("is given room by the arrangement", async () => {
    const map = diagram(["r1", "r2"], [link("n1", "n2")]);

    const across = await arrange(map, "LR");

    expect(across.r2!.x - across.r1!.x - NODE_WIDTH).toBeGreaterThanOrEqual(
      180,
    );
  });
});

describe("labels along the line", () => {
  // n1 below n2: the link is read from the top.
  const corners = new Map([
    ["n1", { x: 0, y: 400 }],
    ["n2", { x: 0, y: 0 }],
  ]);
  const ports = link("n1", "n2", { a_label: "Eth0/2", b_label: "Eth0/0" });
  const options = { direction: "TD" } as const;
  const along = looks(1, "one", { direction: "along" });

  it("turns the label of a vertical link and keeps each port by its device", () => {
    const [shape] = linkShapes([ports], corners, { ...options, looks: along });

    expect(shape!.labels).toMatchObject([
      { angle: 90, text: "Eth0/0 - Eth0/2" },
    ]);
  });

  it("leaves it level unless the link says along", () => {
    const [shape] = linkShapes([ports], corners, {
      ...options,
      looks: looks(1),
    });

    expect(shape!.labels[0]!.angle).toBe(0);
  });

  it("turns one link's label and not another's", () => {
    const shapes = linkShapes([ports, ports], corners, {
      ...options,
      looks: [...looks(1), ...along],
    });

    expect(shapes.map((shape) => shape.labels[0]!.angle)).toEqual([0, 90]);
  });

  it("follows a straight line without ever being upside down", () => {
    const slanted = new Map([
      ["n1", { x: 400, y: 0 }],
      ["n2", { x: 0, y: 400 }],
    ]);

    const [shape] = linkShapes([ports], slanted, {
      direction: "TD",
      looks: looks(1, "one", { direction: "along", shape: "straight" }),
    });
    const [label] = shape!.labels;

    expect(label!.angle).toBeLessThan(0);
    expect(label!.angle).toBeGreaterThan(-90);
    // Read from the lower left: the device there is n2.
    expect(label!.text).toBe("Eth0/0 - Eth0/2");
  });
});

describe("a label at each end", () => {
  // n1 above n2, as in a top-to-bottom map.
  const corners = new Map([
    ["n1", { x: 0, y: 0 }],
    ["n2", { x: 0, y: 224 }],
  ]);
  const ports = link("n1", "n2", { a_label: "Eth0/1", b_label: "Eth0/0" });
  const written = (own: Partial<LabelLook>) =>
    linkShapes([ports], corners, {
      direction: "TD",
      looks: looks(1, "two", own),
    })[0]!.labels;

  it("writes each end in its own direction", () => {
    expect(
      written({ aDirection: "along" }).map((label) => [
        label.text,
        label.angle,
      ]),
    ).toEqual([
      ["Eth0/1", 90],
      ["Eth0/0", 0],
    ]);
    expect(
      written({ bDirection: "along" }).map((label) => label.angle),
    ).toEqual([0, 90]);
  });

  it("writes nothing for a link without labels", () => {
    expect(written({ labels: "none" })).toEqual([]);
  });

  it("keeps a turned label on the straight piece next to its device", () => {
    const turned = written({ aDirection: "along" })[0]!;
    const half = labelSize(turned.text).width / 2;

    expect(turned.at.y - half).toBeGreaterThan(NODE_HEIGHT);
    // The bend is half way down the gap.
    expect(turned.at.y + half).toBeLessThan((NODE_HEIGHT + 224) / 2);
  });
});

describe.each(["bezier", "smart"] as const)("labels on %s lines", (style) => {
  const corners = new Map([
    ["n1", { x: 0, y: 0 }],
    ["n2", { x: 420, y: 260 }],
  ]);
  const ports = link("n1", "n2", { a_label: "Eth0/1", b_label: "Eth0/0" });
  const drawn = (count: "one" | "two", direction: "level" | "along") =>
    linkShapes([ports], corners, {
      direction: "LR",
      looks: looks(1, count, {
        shape: style,
        direction,
        aDirection: direction,
        bDirection: direction,
      }),
    })[0]!;
  const offLine = ({ path, labels }: ReturnType<typeof drawn>) =>
    labels.map(({ at }) => {
      const points = pathPoints(path);
      const total = pathLength(points);
      return Math.min(
        ...Array.from({ length: 401 }, (_, i) => {
          const near = pointAt(points, (total * i) / 400);
          return Math.hypot(near.x - at.x, near.y - at.y);
        }),
      );
    });

  it.each(["one", "two"] as const)("keeps %s label(s) on the line", (count) => {
    for (const distance of offLine(drawn(count, "along"))) {
      expect(distance).toBeLessThan(2);
    }
  });

  it("turns a label with the line, and leaves a level one alone", () => {
    const turned = drawn("one", "along").labels[0]!;
    const points = pathPoints(drawn("one", "along").path);
    const at = Array.from({ length: 401 }, (_, i) =>
      pointAt(points, (pathLength(points) * i) / 400),
    ).find((p) => Math.hypot(p.x - turned.at.x, p.y - turned.at.y) < 2)!;

    const slope = (Math.atan2(at.way.y, at.way.x) * 180) / Math.PI;
    expect(Math.abs(turned.angle)).toBeCloseTo(Math.abs(slope), 0);
    expect(drawn("one", "level").labels[0]!.angle).toBe(0);
  });
});

describe("line shapes", () => {
  it("draws each link in its own shape", () => {
    const corners = new Map([
      ["n1", { x: 0, y: 0 }],
      ["n2", { x: 420, y: 260 }],
    ]);
    const [curved, straight] = linkShapes(
      [link("n1", "n2"), link("n1", "n2")],
      corners,
      {
        direction: "LR",
        looks: [
          ...looks(1, "one", { shape: "bezier" }),
          ...looks(1, "one", { shape: "straight" }),
        ],
      },
    );

    expect(curved!.path).toContain("C");
    expect(straight!.path).not.toContain("C");
  });
});

describe("crowded links", () => {
  // Two devices beside two others, close together: three links compete for the space.
  const corners = new Map([
    ["n1", { x: 0, y: 84 }],
    ["n2", { x: 0, y: 0 }],
    ["n3", { x: 360, y: 7 }],
    ["n4", { x: 360, y: 91 }],
  ]);
  const port = (a: string, b: string) =>
    link(a, b, { a_label: "Eth0/1", b_label: "Eth0/0" });
  const links = [port("n1", "n3"), port("n1", "n4"), port("n2", "n3")];

  it.each(["smoothstep", "step", "straight"] as const)(
    "keeps every %s label on its own line, clear of labels and devices",
    (shape) => {
      const drawn = linkShapes(links, corners, {
        direction: "LR",
        looks: looks(3, "two", { shape }),
      });
      const labels = drawn.flatMap(({ labels }) => labels);
      const size = labelSize("Eth0/1");

      for (const { path, labels: own } of drawn) {
        const points = pathPoints(path);
        for (const { at } of own) {
          const off = Math.min(
            ...Array.from({ length: 801 }, (_, i) => {
              const near = pointAt(points, (pathLength(points) * i) / 800);
              return Math.hypot(near.x - at.x, near.y - at.y);
            }),
          );
          expect(off).toBeLessThan(1);
          for (const corner of corners.values()) {
            const covers =
              Math.abs(corner.x + NODE_WIDTH / 2 - at.x) <
                (NODE_WIDTH + size.width) / 2 &&
              Math.abs(corner.y + NODE_HEIGHT / 2 - at.y) <
                (NODE_HEIGHT + size.height) / 2;
            expect(covers).toBe(false);
          }
        }
      }
      labels.forEach(({ at }, i) =>
        labels.slice(i + 1).forEach((other) => {
          expect(
            Math.abs(at.x - other.at.x) >= size.width ||
              Math.abs(at.y - other.at.y) >= size.height,
          ).toBe(true);
        }),
      );
    },
  );
});

describe("which side each port is written on", () => {
  const ports = link("n1", "n2", { a_label: "Eth0/1", b_label: "Eth0/0" });
  const written = (
    first: { x: number; y: number },
    second: { x: number; y: number },
    shape: "straight" | "smoothstep" | "bezier" = "smoothstep",
    direction: "LR" | "TD" = "TD",
    label: "level" | "along" = "level",
  ) =>
    linkShapes(
      [ports],
      new Map([
        ["n1", first],
        ["n2", second],
      ]),
      {
        direction,
        looks: looks(1, "one", { shape, direction: label }),
      },
    )[0]!.labels[0]!.text;

  it.each(["LR", "TD"] as const)(
    "follows the line on a horizontal piece, whatever the map direction (%s)",
    (direction) => {
      const left = { x: 0, y: 0 };
      // Beside each other, the second a little higher: "upper first" would get this wrong.
      const right = { x: 500, y: -20 };

      expect(written(left, right, "straight", direction)).toBe(
        "Eth0/1 - Eth0/0",
      );
      expect(written(right, left, "straight", direction)).toBe(
        "Eth0/0 - Eth0/1",
      );
    },
  );

  it.each(["straight", "smoothstep", "bezier"] as const)(
    "writes two rows on a vertical %s line, the upper device's port on top",
    (shape) => {
      const top = { x: 0, y: 0 };
      const bottom = { x: 0, y: 300 };

      expect(written(top, bottom, shape)).toBe("Eth0/1\nEth0/0");
      expect(written(bottom, top, shape)).toBe("Eth0/0\nEth0/1");
    },
  );

  it("keeps one row for a turned label, read towards each device", () => {
    const top = { x: 0, y: 0 };
    const bottom = { x: 0, y: 300 };

    expect(written(top, bottom, "straight", "TD", "along")).toBe(
      "Eth0/1 - Eth0/0",
    );
    expect(written(bottom, top, "straight", "TD", "along")).toBe(
      "Eth0/0 - Eth0/1",
    );
  });

  it("is as wide as its longer row and higher", () => {
    expect(labelSize("Eth0/1\nEth0/0").width).toBe(labelSize("Eth0/1").width);
    expect(labelSize("Eth0/1\nEth0/0").height).toBeGreaterThan(
      labelSize("Eth0/1").height,
    );
  });
});

describe("toSvg", () => {
  const map = diagram(
    ["r1<script>", "r2"],
    [link("n1", "n2", { via: ["manual"] })],
  );
  const positions = { "r1<script>": { x: 0, y: 0 }, r2: { x: 400, y: 0 } };

  const options = { direction: "LR" } as const;
  const drawn = {
    links: resolveLinkStyles(map.links, []),
    nodes: {},
  };

  it("writes a valid file with device text escaped and manual links dotted", () => {
    const svg = toSvg(map, positions, options, drawn);
    const parsed = new DOMParser().parseFromString(svg, "image/svg+xml");

    expect(parsed.querySelector("parsererror")).toBeNull();
    expect(parsed.querySelector("script")).toBeNull();
    expect(svg).toContain("r1&lt;script&gt;");
    expect(parsed.querySelector("path")?.getAttribute("stroke-dasharray")).toBe(
      "2 4",
    );
    expect(svg).toContain("Gi0/1");
  });

  it("leaves the port names out of a link without labels", () => {
    const bare = {
      ...drawn,
      links: drawn.links.map((l) => ({ ...l, labels: "none" as const })),
    };

    expect(toSvg(map, positions, options, bare)).not.toContain("Gi0/1");
  });
});
