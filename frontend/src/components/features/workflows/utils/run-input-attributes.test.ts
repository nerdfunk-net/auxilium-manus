import { describe, expect, it } from "vitest";

import type { StaticAttributeDef } from "../types/workflow-persistence";
import {
  collectGetFromUserDeviceParams,
  RUN_PARAM_STEP_KINDS,
  mergeRunInputAttributes,
} from "./run-input-attributes";

describe("mergeRunInputAttributes", () => {
  it("adds required string attrs for get-from-user device_param names", () => {
    const nodes = [
      {
        data: {
          kind: "get-from-user",
          pluginConfig: { device_param: "target_devices" },
        },
      },
    ];
    const merged = mergeRunInputAttributes(nodes, []);
    expect(merged).toEqual([
      { name: "target_devices", type: "string", required: true },
    ] satisfies StaticAttributeDef[]);
  });

  it("preserves existing static attribute declarations", () => {
    const nodes = [
      {
        data: {
          kind: "get-from-user",
          pluginConfig: { device_param: "target_devices" },
        },
      },
    ];
    const existing: StaticAttributeDef[] = [
      { name: "target_devices", type: "string", required: false, default: "router1" },
    ];
    const merged = mergeRunInputAttributes(nodes, existing);
    expect(merged).toEqual(existing);
  });

  it("ignores get-from-user nodes without device_param", () => {
    expect(collectGetFromUserDeviceParams([{ data: { kind: "get-from-user", pluginConfig: {} } }])).toEqual(
      [],
    );
  });

  it("prunes an auto-generated attribute once its get-from-user node is deleted", () => {
    const existing: StaticAttributeDef[] = [
      { name: "target_devices", type: "string", required: true },
    ];
    const merged = mergeRunInputAttributes([], existing);
    expect(merged).toEqual([]);
  });

  it("prunes the old name and adds the new one when device_param is renamed", () => {
    const nodes = [
      {
        data: {
          kind: "get-from-user",
          pluginConfig: { device_param: "devices" },
        },
      },
    ];
    const existing: StaticAttributeDef[] = [
      { name: "target_devices", type: "string", required: true },
    ];
    const merged = mergeRunInputAttributes(nodes, existing);
    expect(merged).toEqual([{ name: "devices", type: "string", required: true }]);
  });

  it("never prunes a hand-customized attribute even when unreferenced", () => {
    const customized: StaticAttributeDef[] = [
      { name: "target_devices", type: "string", required: false, default: "router1" },
      { name: "vlan_id", type: "number", required: true },
    ];
    const merged = mergeRunInputAttributes([], customized);
    expect(merged).toEqual(customized);
  });
});

describe("batfish-init-snapshot network_name run parameter", () => {
  const node = (pluginConfig: Record<string, unknown>) => ({
    data: { kind: "batfish-init-snapshot", pluginConfig },
  });

  it("declares a required string attr when network_name comes from a run parameter", () => {
    const merged = mergeRunInputAttributes(
      [node({ network_name_source: "run_param", network_name_param: "network_name" })],
      [],
    );
    expect(merged).toEqual([{ name: "network_name", type: "string", required: true }]);
  });

  it("ignores a fixed network_name and drops the stale auto-added attr", () => {
    const stale: StaticAttributeDef[] = [{ name: "network_name", type: "string", required: true }];
    expect(mergeRunInputAttributes([node({ network_name_source: "fixed" })], stale)).toEqual([]);
  });
});

describe("batfish-compare-snapshots network run parameter", () => {
  const node = (pluginConfig: Record<string, unknown>) => ({
    data: { kind: "batfish-compare-snapshots", pluginConfig },
  });
  const fromParam = node({ network_source: "run_param", network_param: "network_name" });

  it("declares a required string attr, once when an Init step shares the name", () => {
    const init = {
      data: {
        kind: "batfish-init-snapshot",
        pluginConfig: { network_name_source: "run_param", network_name_param: "network_name" },
      },
    };
    expect(mergeRunInputAttributes([init, fromParam], [])).toEqual([
      { name: "network_name", type: "string", required: true },
    ]);
  });

  it("drops the auto-added attr once the network is fixed again", () => {
    const stale: StaticAttributeDef[] = [{ name: "network_name", type: "string", required: true }];
    expect(mergeRunInputAttributes([node({ network_source: "fixed" })], stale)).toEqual([]);
  });

  it("is a step kind that declares run parameters", () => {
    expect(RUN_PARAM_STEP_KINDS).toContain("batfish-compare-snapshots");
  });
});

describe("batfish-compare-snapshots parameter name changes", () => {
  const node = (network_param: string) => ({
    data: {
      kind: "batfish-compare-snapshots",
      pluginConfig: { network_source: "run_param", network_param },
    },
  });
  const old: StaticAttributeDef[] = [{ name: "old", type: "string", required: true }];

  it("declares nothing for a blank name", () => {
    expect(mergeRunInputAttributes([node("  ")], [])).toEqual([]);
  });

  it("replaces the old auto-added attr after a rename", () => {
    expect(mergeRunInputAttributes([node("new")], old)).toEqual([
      { name: "new", type: "string", required: true },
    ]);
  });
});
