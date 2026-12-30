import { describe, expect, it } from "vitest";

import { parseTopologyProposal, parseTopologyResponse } from "./topology";

const HANDLE = "res_0123456789ab";

describe("parseTopologyProposal", () => {
  it("reads the handle, title and counts", () => {
    expect(
      parseTopologyProposal({
        handle: HANDLE,
        title: "Neighbours of r1",
        counts: { devices: 2, links: 1 },
      }),
    ).toEqual({
      handle: HANDLE,
      title: "Neighbours of r1",
      counts: { devices: 2, links: 1 },
    });
  });

  it.each([
    { handle: "../etc", counts: {} },
    { handle: HANDLE },
    { counts: { devices: 1 } },
  ])("refuses %o", (payload) => {
    expect(parseTopologyProposal(payload)).toBeNull();
  });
});

describe("parseTopologyResponse", () => {
  it("keeps the notes that are text", () => {
    expect(
      parseTopologyResponse({
        title: "t",
        source: "flowchart LR",
        notes: ["a", 3],
      }),
    ).toEqual({ title: "t", source: "flowchart LR", notes: ["a"] });
  });

  it.each([null, { source: "" }, { source: "x".repeat(50_001) }])(
    "refuses a source that cannot be drawn",
    (raw) => {
      expect(parseTopologyResponse(raw)).toBeNull();
    },
  );
});
