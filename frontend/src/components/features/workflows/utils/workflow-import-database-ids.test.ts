import { describe, expect, it } from "vitest";

import {
  applyDatabaseIdRemap,
  buildDatabaseIdRemapRequirements,
} from "./workflow-import";
import { DATABASE_ID_REFERENCE_KINDS } from "./workflow-reference-kinds";

type Node = Record<string, unknown>;
const node = (kind: string, pluginConfig: Record<string, unknown>): Node => ({
  id: `${kind}-${JSON.stringify(pluginConfig)}`,
  data: { kind, pluginConfig },
});

const kindFor = (configKey: string) => {
  const found = DATABASE_ID_REFERENCE_KINDS.find((k) => k.configKey === configKey);
  if (!found) throw new Error(configKey);
  return found;
};
const WORKFLOW = kindFor("workflow_id");
const INVENTORY = kindFor("inventory_id");

describe("buildDatabaseIdRemapRequirements", () => {
  it("asks even when the id exists on the target as a different object", () => {
    const nodes = [node("start-workflow", { workflow_id: 84, workflow_name: "Backup" })];
    const result = buildDatabaseIdRemapRequirements(nodes, WORKFLOW, [{ id: 84, name: "Other" }]);
    expect(result).toEqual([{ id: 84, name: "Backup", suggestedId: null }]);
  });

  it("suggests the target whose name matches exactly one", () => {
    const nodes = [node("start-workflow", { workflow_id: 84, workflow_name: "Backup" })];
    const result = buildDatabaseIdRemapRequirements(nodes, WORKFLOW, [
      { id: 3, name: "Backup" },
      { id: 4, name: "Other" },
    ]);
    expect(result).toEqual([{ id: 84, name: "Backup", suggestedId: 3 }]);
  });

  it("suggests nothing for an ambiguous name", () => {
    const nodes = [node("start-workflow", { workflow_id: 84, workflow_name: "Backup" })];
    const result = buildDatabaseIdRemapRequirements(nodes, WORKFLOW, [
      { id: 3, name: "Backup" },
      { id: 4, name: "Backup" },
    ]);
    expect(result[0].suggestedId).toBeNull();
  });

  it("suggests nothing when the file carries no name", () => {
    const nodes = [node("start-workflow", { workflow_id: 84 })];
    const result = buildDatabaseIdRemapRequirements(nodes, WORKFLOW, [{ id: 84, name: "x" }]);
    expect(result).toEqual([{ id: 84, name: null, suggestedId: null }]);
  });

  it("lists each old id once, sorted, and skips empty values", () => {
    const nodes = [
      node("get-nautobot-devices", { inventory_id: 3, inventory_name: "Core" }),
      node("get-nautobot-devices", { inventory_id: 1, inventory_name: "Edge" }),
      node("get-nautobot-devices", { inventory_id: 3, inventory_name: "Core" }),
      node("get-nautobot-devices", { inventory_id: null }),
      node("get-nautobot-devices", { inventory_id: "" }),
      node("get-nautobot-devices", {}),
    ];
    const result = buildDatabaseIdRemapRequirements(nodes, INVENTORY, []);
    expect(result.map((r) => r.id)).toEqual([1, 3]);
  });
});

describe("applyDatabaseIdRemap", () => {
  it("rewrites the id and the companion name, leaving other nodes alone", () => {
    const nodes = [
      node("start-workflow", { workflow_id: 84, workflow_name: "Backup" }),
      node("start-workflow", { workflow_id: 5, workflow_name: "Keep" }),
    ];
    const out = applyDatabaseIdRemap(nodes, WORKFLOW, new Map([[84, { id: 3, name: "Backup v2" }]]));
    const cfg = (n: Node) => (n.data as { pluginConfig: Record<string, unknown> }).pluginConfig;
    expect(cfg(out[0])).toMatchObject({ workflow_id: 3, workflow_name: "Backup v2" });
    expect(cfg(out[1])).toMatchObject({ workflow_id: 5, workflow_name: "Keep" });
    expect(cfg(nodes[0]).workflow_id).toBe(84); // input not mutated
  });

  it("writes null and clears the name for a target of null (leave empty)", () => {
    const nodes = [node("start-workflow", { workflow_id: 84, workflow_name: "Backup" })];
    const out = applyDatabaseIdRemap(nodes, WORKFLOW, new Map([[84, null]]));
    const cfg = (out[0].data as { pluginConfig: Record<string, unknown> }).pluginConfig;
    expect(cfg.workflow_id).toBeNull();
    expect(cfg.workflow_name).toBe("");
  });

  const TEMPLATE = DATABASE_ID_REFERENCE_KINDS.find((k) => k.configKey === "template_id")!;
  const ids = (nodes: Node[]) =>
    nodes.map((n) => ((n.data as Node).pluginConfig as Node).template_id);
  const target = (id: number) => ({ id, name: "" });

  it("remaps numbers and numeric strings", () => {
    const out = applyDatabaseIdRemap(
      [node("a", { template_id: 1 }), node("b", { template_id: "2" })],
      TEMPLATE,
      new Map([
        [1, target(10)],
        [2, target(20)],
      ]),
    );
    expect(ids(out)).toEqual([10, 20]);
  });

  it("applies a swap (1<->2) in a single pass without chaining", () => {
    const out = applyDatabaseIdRemap(
      [node("a", { template_id: 1 }), node("b", { template_id: 2 })],
      TEMPLATE,
      new Map([
        [1, target(2)],
        [2, target(1)],
      ]),
    );
    expect(ids(out)).toEqual([2, 1]);
  });

  it("leaves unmapped, empty and non-integer values alone", () => {
    const out = applyDatabaseIdRemap(
      [
        node("a", { template_id: 99 }),
        node("b", { template_id: "" }),
        node("c", { template_id: null }),
        node("d", { template_id: "x" }),
        node("e", { template_id: 1.5 }),
        node("f", { template_id: true }),
      ],
      TEMPLATE,
      new Map([[1, target(10)]]),
    );
    expect(ids(out)).toEqual([99, "", null, "x", 1.5, true]);
  });

  it("does not mutate the input", () => {
    const original = [node("a", { template_id: 1 })];
    const snapshot = structuredClone(original);
    applyDatabaseIdRemap(original, TEMPLATE, new Map([[1, target(2)]]));
    expect(original).toEqual(snapshot);
  });
});
