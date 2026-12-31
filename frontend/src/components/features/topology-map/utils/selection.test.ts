import { beforeEach, describe, expect, it } from "vitest";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { DiagramLink } from "../types/topology-map";
import { selectedLinkIndexes } from "./link-identity";

const link = (
  a: string,
  aPort: string,
  b: string,
  bPort: string,
): DiagramLink => ({
  a,
  a_id: a,
  a_port: aPort,
  a_label: aPort,
  b,
  b_id: b,
  b_port: bPort,
  b_label: bPort,
  via: ["cdp"],
});

const LINKS = [
  link("R1", "e1", "SW1", "e1"),
  link("R1", "e2", "SW2", "e1"),
  link("R2", "e1", "SW2", "e2"),
];

describe("selection", () => {
  const store = useTopologyMapStore;
  const nodes = () => store.getState().selection.nodes;
  const links = (drawn = LINKS) =>
    selectedLinkIndexes(drawn, store.getState().selection.links);
  beforeEach(() => store.getState().reset());

  it("selects one thing, and adds to or takes from the selection", () => {
    store.getState().selectNode("R1", false);
    store.getState().selectLink(LINKS, 1, true);
    store.getState().selectNode("R2", true);
    expect(nodes()).toEqual(["R1", "R2"]);
    expect(links()).toEqual([1]);

    store.getState().selectNode("r1", true);
    store.getState().selectLink(LINKS, 1, true);
    expect(nodes()).toEqual(["R2"]);
    expect(links()).toEqual([]);

    store.getState().selectLink(LINKS, 0, false);
    expect(nodes()).toEqual([]);
    expect(links()).toEqual([0]);

    store.getState().clearSelection();
    expect(links()).toEqual([]);
  });

  it("keeps a selected link when the answer is reordered", () => {
    store.getState().selectLink(LINKS, 0, false);

    expect(links([...LINKS].reverse())).toEqual([2]);
  });

  it("selects all links of devices", () => {
    store.getState().selectLinksOf(LINKS, ["sw2"]);

    expect(links()).toEqual([1, 2]);
    expect(nodes()).toEqual([]);
  });

  it("drops a removed device and its links", () => {
    store.getState().selectNode("R1", false);
    store.getState().selectLink(LINKS, 0, true);
    store.getState().selectLink(LINKS, 2, true);

    store.getState().removeDevice("R1");

    expect(nodes()).toEqual([]);
    expect(links()).toEqual([2]);
  });
});
