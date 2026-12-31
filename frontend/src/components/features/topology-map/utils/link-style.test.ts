import { beforeEach, describe, expect, it } from "vitest";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { SavedLinkStyle } from "../types/styles";
import type { DiagramLink, LinkOrigin } from "../types/topology-map";
import {
  linkRefs,
  matchLinkStyles,
  resetLinkStyles,
  setLinkStyles,
} from "./link-identity";
import { resolveLinkStyle } from "./link-style";

function link(
  a: string,
  aPort: string,
  b: string,
  bPort: string,
  via: LinkOrigin[] = ["cdp"],
): DiagramLink {
  return {
    a,
    a_id: a,
    a_port: aPort,
    a_label: aPort,
    b,
    b_id: b,
    b_port: bPort,
    b_label: bPort,
    via,
  };
}

const colours = (links: DiagramLink[], saved: SavedLinkStyle[]) =>
  matchLinkStyles(links, saved).map((found) => found?.style.color);

const paint = (
  links: DiagramLink[],
  index: number,
  saved: SavedLinkStyle[] = [],
) => setLinkStyles(saved, links, [index], { color: "red" });

describe("link identity", () => {
  const first = link("R1", "Eth0/1", "SW1", "Eth0/0");
  const second = link("R1", "Eth0/2", "SW1", "Eth0/3");

  it("keeps a setting on its link when others are added or reordered", () => {
    const saved = paint([first, second], 1);

    expect(
      colours([link("R2", "g1", "R1", "g2"), second, first], saved),
    ).toEqual([undefined, "red", undefined]);
  });

  it("finds the link with its ends swapped and in another case", () => {
    const saved = paint([first], 0);

    expect(colours([link("sw1", "ETH0/0", "r1", "eth0/1")], saved)).toEqual([
      "red",
    ]);
  });

  it("finds the link when the far port is learned or changes", () => {
    const saved = paint([link("R1", "Eth0/1", "SW1", "")], 0);

    expect(colours([first], saved)).toEqual(["red"]);
    expect(colours([link("SW1", "Eth0/9", "R1", "Eth0/1")], saved)).toEqual([
      "red",
    ]);
  });

  it("does not move a setting to another cable or another neighbour", () => {
    const saved = paint([first], 0);

    expect(colours([second], saved)).toEqual([undefined]);
    expect(colours([link("R1", "Eth0/1", "SW2", "Eth0/0")], saved)).toEqual([
      undefined,
    ]);
  });

  it("gives each setting to one link only, the exact one first", () => {
    const saved = paint([first], 0);
    const sharing = link("R1", "Eth0/1", "SW1", "Eth0/7");

    expect(colours([sharing, first], saved)).toEqual([undefined, "red"]);
  });

  it("tells links without ports apart by their order", () => {
    const links = [link("R1", "", "SW1", ""), link("SW1", "", "R1", "")];

    expect(linkRefs(links).map((ref) => ref.ordinal)).toEqual([0, 1]);
    expect(colours(links, paint(links, 1))).toEqual([undefined, "red"]);
  });

  it("follows the only link of two devices when it gets its first port names", () => {
    const saved = paint([link("R1", "", "SW1", "")], 0);

    expect(colours([first], saved)).toEqual(["red"]);
    expect(colours([first, second], saved)).toEqual([undefined, undefined]);
  });

  it("merges a change into what was set before and learns the new ports", () => {
    const early = setLinkStyles([], [link("R1", "Eth0/1", "SW1", "")], [0], {
      color: "red",
    });
    const saved = setLinkStyles(early, [first], [0], { line: "dashed" });

    expect(saved).toHaveLength(1);
    expect(saved[0]!.style).toEqual({ color: "red", line: "dashed" });
    expect(saved[0]!.ref.ends.map((end) => end.port).sort()).toEqual([
      "eth0/0",
      "eth0/1",
    ]);
  });

  it("changes several links at once and resets only the chosen ones", () => {
    const both = setLinkStyles([], [first, second], [0, 1], { labels: "two" });

    expect(both).toHaveLength(2);
    expect(resetLinkStyles(both, [first, second], [0])).toEqual([both[1]]);
  });
});

describe("link style", () => {
  const plain = link("R1", "Eth0/1", "SW1", "Eth0/0");

  it("starts from the built-in look", () => {
    expect(resolveLinkStyle(plain)).toEqual({
      labels: "one",
      shape: "smoothstep",
      line: "solid",
      color: "default",
      direction: "level",
      aDirection: "level",
      bDirection: "level",
    });
  });

  it("draws a link added by hand dotted until the user picks a line", () => {
    const manual = link("R1", "", "SW1", "", ["manual"]);

    expect(resolveLinkStyle(manual).line).toBe("dotted");
    expect(resolveLinkStyle(manual, { line: "solid" }).line).toBe("solid");
  });

  it("keeps each end's label direction with its device when the ends swap", () => {
    const [saved] = setLinkStyles([], [plain], [0], {
      endDirections: { sw1: "along" },
    });
    const swapped = link("SW1", "Eth0/0", "R1", "Eth0/1");

    expect(resolveLinkStyle(plain, saved!.style).bDirection).toBe("along");
    expect(resolveLinkStyle(swapped, saved!.style).aDirection).toBe("along");
    expect(resolveLinkStyle(swapped, saved!.style).bDirection).toBe("level");
  });
});

describe("styles in the store", () => {
  const store = useTopologyMapStore;
  beforeEach(() => store.getState().reset());

  it("drops the settings of a removed device and its links", () => {
    const links = [
      link("R1", "e1", "SW1", "e2"),
      link("R2", "e1", "SW2", "e2"),
    ];
    store.getState().setLinkStyle(links, [0, 1], { color: "blue" });
    store.getState().setNodeStyle(["R1", "R2"], { color: "green" });

    store.getState().removeDevice("r1");

    expect(store.getState().linkStyles).toHaveLength(1);
    expect(store.getState().nodeStyles).toEqual({ r2: { color: "green" } });
  });

  it("forgets the settings with another source, and resets single ones", () => {
    const links = [link("R1", "e1", "SW1", "e2")];
    store.getState().setLinkStyle(links, [0], { color: "blue" });
    store.getState().setNodeStyle(["R1"], { color: "green" });

    store.getState().resetNodeStyle(["r1"]);
    store.getState().resetLinkStyle(links, [0]);
    expect(store.getState().linkStyles).toEqual([]);
    expect(store.getState().nodeStyles).toEqual({});

    store.getState().setLinkStyle(links, [0], { color: "blue" });
    store.getState().setSourceId("other");
    expect(store.getState().linkStyles).toEqual([]);
  });
});
