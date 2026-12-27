import { describe, expect, it } from "vitest";

import { computePorts, parsePortPanelProposal, parsePortPanelResponse } from "./port-panel";

const BLOCK = { prefix: "Gi1/0/", first: 1, count: 4, rows: 2, size: 22, gap: 6, x: 16, y: 16, names: null };

describe("computePorts", () => {
  it("fills column by column, odd ports on top", () => {
    const ports = computePorts({ padding: 16, blocks: [BLOCK] });

    expect(ports.map((p) => [p.name, p.x, p.y, p.labelAbove])).toEqual([
      ["Gi1/0/1", 16, 16, true],
      ["Gi1/0/2", 16, 44, false],
      ["Gi1/0/3", 44, 16, true],
      ["Gi1/0/4", 44, 44, false],
    ]);
  });
});

describe("computePorts on a generic switch", () => {
  it("keeps the sockets without a port empty", () => {
    const ports = computePorts({
      padding: 16,
      blocks: [{ ...BLOCK, prefix: "", names: ["Gi1/0/7"] }],
    });

    expect(ports.map((p) => [p.name, p.number])).toEqual([
      ["Gi1/0/7", 7],
      [null, null],
      [null, null],
      [null, null],
    ]);
  });
});

describe("parsePortPanelResponse", () => {
  it("reads the answer and calls an unknown state unknown", () => {
    const data = parsePortPanelResponse({
      device: "LAB",
      layout: { padding: 8, blocks: [BLOCK, { ...BLOCK, rows: 0 }, { ...BLOCK, rows: 5 }, { ...BLOCK, size: 9000 }] },
      layout_origin: "model",
      partial: false,
      ports: [{ name: "Gi1/0/1", state: "weird", detail: "x" }],
    });

    expect(data?.layout.blocks).toHaveLength(1);
    expect(data?.ports[0].state).toBe("unknown");
  });

  it("refuses an answer it cannot draw", () => {
    expect(parsePortPanelResponse({ layout: { blocks: [] }, ports: [] })).toBeNull();
  });
});

describe("parsePortPanelProposal", () => {
  it("needs a well-formed handle", () => {
    expect(parsePortPanelProposal({ handle: "../x", counts: {} })).toBeNull();
    expect(
      parsePortPanelProposal({ handle: "res_0123456789ab", device: "LAB", counts: { up: 2 } }),
    ).toMatchObject({ counts: { up: 2, down: 0, disabled: 0 } });
  });
});
