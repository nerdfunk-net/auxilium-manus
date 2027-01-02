import { describe, expect, it } from "vitest";

import { fromContent, type MapState, toContent } from "./saved-map";

const STATE: MapState = {
  sourceId: "main",
  devices: [
    {
      name: "r1",
      origin: "live",
      driver: "",
      status: "ready",
      error: null,
      ip: "10.0.0.1",
      links: [],
      notes: ["n"],
    },
    {
      name: "r2",
      origin: "nautobot",
      driver: "",
      status: "error",
      error: "not reachable",
      ip: null,
      links: [],
      notes: [],
    },
  ],
  manualLinks: [{ id: "1", a: "r1", aPort: "Gi0/1", b: "r2", bPort: "" }],
  view: { hideNeighbors: true, direction: "TD" },
  positions: { r1: { x: 1, y: 2 } },
  layout: { template: "spine-leaf" },
  annotations: [
    {
      id: "a1",
      kind: "box",
      x: 0,
      y: 0,
      width: 300,
      height: 200,
      text: "Building A",
      color: "blue",
      size: "large",
      line: "dashed",
      rising: false,
      templated: false,
    },
  ],
  linkStyles: [
    {
      ref: {
        ends: [
          { device: "r1", port: "gi0/1" },
          { device: "r2", port: "" },
        ],
        ordinal: 0,
      },
      style: { color: "red", endDirections: { r1: "along" } },
    },
  ],
  nodeStyles: { r1: { color: "blue" } },
  deviceFunctions: { r2: "Spine" },
};

describe("saved map", () => {
  it("comes back as it was saved", () => {
    expect(fromContent(toContent(STATE))).toEqual(STATE);
  });

  it("reads the functions set by hand by device name in lower case", () => {
    const content = { ...toContent(STATE), device_functions: { R2: "Leaf" } };

    expect(fromContent(content).deviceFunctions).toEqual({ r2: "Leaf" });
  });

  it("drops the empty values the server fills in", () => {
    const content = toContent(STATE);
    const loaded = fromContent({
      ...content,
      annotations: content.annotations!.map(
        // eslint-disable-next-line @typescript-eslint/no-unused-vars
        ({ rising, ...annotation }) => annotation as never,
      ),
      link_styles: [
        {
          ref: STATE.linkStyles[0]!.ref,
          style: {
            color: "red",
            labels: null,
            end_directions: null,
          } as never,
        },
      ],
      node_styles: { r1: { color: null } as never },
    });

    expect(loaded.annotations.every((a) => a.rising === false)).toBe(true);
    expect(loaded.linkStyles[0]!.style).toStrictEqual({ color: "red" });
    expect(loaded.nodeStyles.r1).toStrictEqual({});
  });
});
