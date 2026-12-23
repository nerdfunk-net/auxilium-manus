import { describe, expect, it } from "vitest";

import { collectChildRunInputReferences, collectNautobotIdReferences } from "./workflow-import-nautobot-ids";

const UUID = "c6d1280f-eb9d-4f55-aa50-82e91cc07436";
const node = (kind: string, pluginConfig: Record<string, unknown>, title?: string) => ({
  id: kind,
  data: { kind, title, pluginConfig },
});
const tree = (...values: string[]) => ({
  id: "root",
  logic: "AND",
  negate: false,
  items: values.map((value, i) => ({ id: `c${i}`, field: "location", operator: "eq", value })),
});

describe("collectNautobotIdReferences", () => {
  it("finds a literal job id and names the step by its title", () => {
    expect(collectNautobotIdReferences([node("start-nautobot-job", { job_id: UUID }, "Run job")])).toEqual([
      { stepTitle: "Run job", kind: "start-nautobot-job", field: "job_id", count: 1 },
    ]);
  });

  it.each(["ip_id", "vlan_id", "prefix_id", "device_id", "job_uuid"])(
    "finds a literal UUID in %s but not a {path} expression",
    (field) => {
      expect(collectNautobotIdReferences([node("x", { [field]: UUID })])).toHaveLength(1);
      expect(collectNautobotIdReferences([node("x", { [field]: "{custom.ip_id}" })])).toEqual([]);
      expect(collectNautobotIdReferences([node("x", { [field]: "" })])).toEqual([]);
    },
  );

  it("counts the device UUIDs of a static list", () => {
    const [ref] = collectNautobotIdReferences([node("get-nautobot-devices", { device_ids: [UUID, "b"] })]);
    expect(ref).toMatchObject({ field: "device_ids", count: 2 });
    expect(collectNautobotIdReferences([node("get-nautobot-devices", { device_ids: [] })])).toEqual([]);
  });

  it("counts the contact, role and status UUIDs of assignments", () => {
    const assignments = [{ kind: "contact", id: UUID, name: "Ann", role_id: UUID, status_id: "" }, null];
    expect(collectNautobotIdReferences([node("assign-nautobot-contact", { assignments })])).toMatchObject([
      { field: "assignments", count: 2 },
    ]);
  });

  it("counts UUID values in a filter tree, including nested groups, and ignores names", () => {
    const filter = tree(UUID, "Berlin");
    filter.items.push({ ...tree(UUID), id: "g" } as never);
    const [ref] = collectNautobotIdReferences([node("get-nautobot-devices", { device_filter: filter })]);
    expect(ref).toMatchObject({ field: "device_filter", count: 2 });
    expect(collectNautobotIdReferences([node("get-nautobot-devices", { device_filter: tree("Berlin") })])).toEqual([]);
  });

  it("falls back to the kind when the step has no title, and skips nodes without a config", () => {
    expect(collectNautobotIdReferences([node("start-nautobot-job", { job_id: UUID })])[0].stepTitle).toBe(
      "start-nautobot-job",
    );
    expect(collectNautobotIdReferences([{ id: "n", data: {} }, { id: "m" }])).toEqual([]);
  });
});

describe("collectChildRunInputReferences", () => {
  it("lists the inputs a step passes to the workflow it starts", () => {
    const nodes = [
      node("start-workflow", { run_inputs: { inventory: 3, cred: "lab" } }, "Run backup"),
      node("start-workflow", { run_inputs: {} }),
      node("start-workflow", {}),
      node("start-workflow", { run_inputs: ["x"] }),
    ];
    expect(collectChildRunInputReferences(nodes)).toEqual([
      { stepTitle: "Run backup", inputNames: ["inventory", "cred"] },
    ]);
  });
});
