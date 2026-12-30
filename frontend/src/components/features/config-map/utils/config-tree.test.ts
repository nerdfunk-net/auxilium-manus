import { describe, expect, it } from "vitest";

import type { ConfigMapData } from "../types/config-map";
import { buildMapTree, sectionText } from "./config-tree";
import { inlineSvgColors, svgFileName } from "./export-svg";

const DATA: ConfigMapData = {
  title: "LAB",
  repository: "configs",
  committed_at: null,
  groups: [
    {
      name: "Routing",
      children: [
        {
          text: "router bgp 65000",
          children: [
            {
              text: " address-family ipv4",
              children: [{ text: "  network 10.0.0.0", children: [] }],
            },
          ],
        },
        { text: "ip route 0.0.0.0 0.0.0.0 10.0.0.1", children: [] },
      ],
    },
  ],
};

describe("buildMapTree", () => {
  it("shows only the groups and folds everything below them", () => {
    const tree = buildMapTree(DATA);

    expect(tree.folded).toEqual(["n.0.0.0", "n.0.0", "n.0"]);
    expect(tree.defaultFolded).toEqual(tree.folded);
  });

  it("gives a section window only to nodes with lines below them", () => {
    const [bgp, route] = buildMapTree(DATA).root.children[0].children;

    expect(bgp.notes[0].block).toEqual({
      type: "code",
      value: "router bgp 65000\n address-family ipv4\n  network 10.0.0.0",
    });
    expect(route.notes).toEqual([]);
    expect(buildMapTree(DATA).root.children[0].notes).toEqual([]);
  });

  it("opens the branches that lead to a match, whatever the case", () => {
    const tree = buildMapTree(DATA, "NETWORK 10");

    expect(tree.matches).toEqual(["n.0.0.0.0"]);
    expect(tree.folded).toEqual([]);
    expect(tree.root.children[0].children[0].children[0].children[0].content[0].type).toBe("strong");
  });

  it("keeps everything folded as before when nothing matches", () => {
    const tree = buildMapTree(DATA, "nothing");

    expect(tree.matches).toEqual([]);
    expect(tree.folded).toEqual(tree.defaultFolded);
  });
});

describe("a heading", () => {
  const route = { text: "ip route 0.0.0.0 0.0.0.0 10.0.0.1", children: [] };
  const data: ConfigMapData = {
    ...DATA,
    groups: [
      { name: "Routing", children: [{ text: "Static routes", heading: true, children: [route] }] },
    ],
  };

  it("lists only its config lines in the window", () => {
    const heading = buildMapTree(data).root.children[0].children[0];

    expect(heading.notes[0].block).toEqual({ type: "code", value: route.text });
  });

  it("is not a search match itself", () => {
    expect(buildMapTree(data, "static").matches).toEqual([]);
  });
});

describe("interface status", () => {
  const port = (name: string, ...lines: string[]) => ({
    text: `interface ${name}`,
    children: lines.map((text) => ({ text: ` ${text}`, children: [] })),
  });
  const [plain, down, enabled] = buildMapTree({
    ...DATA,
    groups: [
      {
        name: "Interfaces",
        children: [
          port("Gi0/1", "description no shutdown here"),
          port("Gi0/2", "shutdown"),
          port("Gi0/3", "no shutdown"),
        ],
      },
    ],
  }).root.children[0].children;

  it("is down only with a shutdown line", () => {
    expect([plain, down, enabled].map((node) => node.data.status)).toEqual(["up", "down", "up"]);
  });

  it("colors the lines below the interface the same way", () => {
    expect(down.children[0].data.status).toBe("down");
  });

  it("leaves other lines alone", () => {
    expect(buildMapTree(DATA).root.children[0].children[0].data).toEqual({});
  });
});

describe("sectionText", () => {
  it("removes the indentation of the section itself", () => {
    expect(
      sectionText({ text: " address-family ipv4", children: [{ text: "  network 1", children: [] }] }),
    ).toBe("address-family ipv4\n network 1");
  });
});

describe("export", () => {
  it("writes colors into the file and hides the icon", () => {
    const svg =
      '<svg><style>.x{}</style><path style="stroke:var(--mm-note-dot)"/><path style="fill:var(--mm-text);stroke:var(--mm-gone)"/></svg>';

    expect(inlineSvgColors(svg, { "mm-text": "#333", "mm-note-dot": "#999" })).toBe(
      '<svg><path style="stroke:none"/><path style="fill:#333;stroke:currentColor"/></svg>',
    );
  });

  it("builds a safe file name", () => {
    expect(svgFileName("core sw/1.lab")).toBe("core_sw_1.lab.svg");
  });
});
