import { describe, expect, it } from "vitest";

import { fillReferenceNames, namedReferenceKeysMissingName } from "./workflow-export";

type Node = Record<string, unknown>;
const node = (kind: string, pluginConfig: Record<string, unknown>): Node => ({
  id: `${kind}-${JSON.stringify(pluginConfig)}`,
  data: { kind, pluginConfig },
});
const cfg = (n: Node) => (n.data as { pluginConfig: Record<string, unknown> }).pluginConfig;

describe("fillReferenceNames", () => {
  it("writes the target's name next to an id that has none", () => {
    const nodes = [node("open-change-request", { deploy_workflow_id: 7 })];
    const out = fillReferenceNames(nodes, { deploy_workflow_id: [{ id: 7, name: "From Change Request" }] });
    expect(cfg(out[0]).deploy_workflow_name).toBe("From Change Request");
    expect(cfg(nodes[0]).deploy_workflow_name).toBeUndefined(); // input untouched
  });

  it("keeps a name the step already stores", () => {
    const nodes = [node("start-workflow", { workflow_id: 7, workflow_name: "Kept" })];
    const out = fillReferenceNames(nodes, { workflow_id: [{ id: 7, name: "Other" }] });
    expect(cfg(out[0]).workflow_name).toBe("Kept");
  });

  it("leaves the node alone when the target is unknown or the id is empty", () => {
    const nodes = [
      node("open-change-request", { deploy_workflow_id: 99 }),
      node("open-change-request", { deploy_workflow_id: null }),
    ];
    const out = fillReferenceNames(nodes, { deploy_workflow_id: [{ id: 7, name: "X" }] });
    expect(cfg(out[0]).deploy_workflow_name).toBeUndefined();
    expect(cfg(out[1]).deploy_workflow_name).toBeUndefined();
  });
});

describe("namedReferenceKeysMissingName", () => {
  it("lists the id kinds with an id but no name, so only those lists are fetched", () => {
    const nodes = [
      node("open-change-request", { deploy_workflow_id: 7 }),
      node("start-workflow", { workflow_id: 3, workflow_name: "Named" }),
      node("get-nautobot-devices", { inventory_id: 2 }),
    ];
    expect(namedReferenceKeysMissingName(nodes).sort()).toEqual(["deploy_workflow_id", "inventory_id"]);
  });
});
