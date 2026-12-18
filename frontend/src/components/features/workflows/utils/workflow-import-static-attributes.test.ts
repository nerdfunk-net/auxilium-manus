import { describe, expect, it } from "vitest";

import type { StaticAttributeDef } from "../types/workflow-persistence";
import {
  applyNodesToStaticAttributes,
  staticAttributeReferenceNodes,
} from "./workflow-import-static-attributes";

const attrs: StaticAttributeDef[] = [
  { name: "label", type: "string", default: "x", required: false },
  { name: "inv", type: "reference", ref_kind: "inventory", default: 3, required: false },
  { name: "cred", type: "reference", ref_kind: "credential", default: "lab", required: false },
  { name: "noDefault", type: "reference", ref_kind: "inventory", required: true },
  { name: "inv2", type: "reference", ref_kind: "inventory", default: "5", required: false },
];

const cfg = (n: Record<string, unknown>) =>
  (n.data as { pluginConfig: Record<string, unknown> }).pluginConfig;

describe("staticAttributeReferenceNodes", () => {
  it("turns each reference default into a node the id and credential collectors understand", () => {
    const nodes = staticAttributeReferenceNodes(attrs);
    expect(nodes.map(cfg)).toEqual([{ inventory_id: 3 }, { credential_reference: "lab" }, { inventory_id: 5 }]);
  });

  it("skips plain attributes and references without a default", () => {
    expect(staticAttributeReferenceNodes([attrs[0], attrs[3]])).toEqual([]);
  });
});

describe("applyNodesToStaticAttributes", () => {
  it("writes the remapped values back, and drops the default of a reference set to nothing", () => {
    const nodes = staticAttributeReferenceNodes(attrs);
    cfg(nodes[0]).inventory_id = 9;
    cfg(nodes[1]).credential_reference = "other";
    cfg(nodes[2]).inventory_id = null;
    const out = applyNodesToStaticAttributes(attrs, nodes);
    expect(out[1].default).toBe(9);
    expect(out[2].default).toBe("other");
    expect("default" in out[4]).toBe(false);
    expect(out[0]).toEqual(attrs[0]);
    expect(attrs[1].default).toBe(3); // input untouched
  });

  it("keeps an unchanged default as it was", () => {
    const out = applyNodesToStaticAttributes(attrs, staticAttributeReferenceNodes(attrs));
    expect(out[1].default).toBe(3);
    expect(out[4].default).toBe("5");
  });
});
