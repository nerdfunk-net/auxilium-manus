import { describe, expect, it } from "vitest";

import type { PluginDefinition, PluginPermissionRule } from "../types/plugin-registry";
import type { PaletteGroup, PaletteItem } from "./step-catalog";
import {
  describePermissionRule,
  missingRequiredPermissions,
  withMissingPermissions,
} from "./step-permissions";

function plugin(id: string, required?: string[]): PluginDefinition {
  return {
    id,
    name: id,
    overview: "",
    description: "",
    artifact_type: "command_execution",
    directory: id,
    enabled: true,
    requires: [],
    produces: [],
    consumes: [],
    requires_parsed: [],
    produces_parsed: [],
    outcomes: [],
    metadata: { configuration_input: [] },
    ...(required ? { required_permissions: required } : {}),
  };
}

function item(kind: string): PaletteItem {
  return { kind, title: kind, paletteCategory: "x" } as unknown as PaletteItem;
}

describe("missingRequiredPermissions", () => {
  it("is empty for a step that declares nothing, or declares the field as absent", () => {
    expect(missingRequiredPermissions([], plugin("a"))).toEqual([]);
    expect(missingRequiredPermissions([], plugin("a", []))).toEqual([]);
  });

  it("lists what the user does not hold, in the declared order", () => {
    const step = plugin("a", ["sources.pyats:read", "sources.pyats:execute", "devices.config:replace"]);
    expect(missingRequiredPermissions(["sources.pyats:execute"], step)).toEqual([
      "sources.pyats:read",
      "devices.config:replace",
    ]);
  });

  it("is empty when the user holds everything", () => {
    expect(missingRequiredPermissions(["netmiko:execute", "x:y"], plugin("a", ["netmiko:execute"]))).toEqual(
      [],
    );
  });
});

describe("withMissingPermissions", () => {
  const groups: PaletteGroup[] = [
    { categoryKey: "c", label: "C", items: [item("run-command"), item("log-message")] },
  ];
  const plugins = [plugin("run-command", ["netmiko:execute"]), plugin("log-message", [])];

  it("marks only the steps the user lacks a permission for", () => {
    const [group] = withMissingPermissions(groups, plugins, []);
    expect(group.items.map((entry) => [entry.kind, entry.missingPermissions])).toEqual([
      ["run-command", ["netmiko:execute"]],
      ["log-message", []],
    ]);
  });

  it("marks nothing for a user who holds the permission", () => {
    const [group] = withMissingPermissions(groups, plugins, ["netmiko:execute"]);
    expect(group.items.every((entry) => (entry.missingPermissions ?? []).length === 0)).toBe(true);
  });

  it("does not change its input", () => {
    withMissingPermissions(groups, plugins, []);
    expect(groups[0].items[0]).not.toHaveProperty("missingPermissions");
  });

  it("leaves a step it has no definition for unmarked", () => {
    const [group] = withMissingPermissions(groups, [], []);
    expect(group.items.map((entry) => entry.missingPermissions ?? [])).toEqual([[], []]);
  });
});

describe("describePermissionRule", () => {
  const base: PluginPermissionRule = { config_key: "source", require: ["git.files:read"] };

  it("says when a text matches", () => {
    expect(describePermissionRule({ ...base, equals: "git" })).toBe("git.files:read when source is git");
  });

  it("says when a flag is on", () => {
    expect(
      describePermissionRule({ config_key: "push", is_true: true, require: ["git.operations:execute"] }),
    ).toBe("git.operations:execute when push is on");
  });

  it("says when a value is set", () => {
    expect(
      describePermissionRule({
        config_key: "nautobot_source_id",
        is_set: true,
        require: ["sources.nautobot:read"],
      }),
    ).toBe("sources.nautobot:read when nautobot_source_id is set");
  });

  it("says when a value is none of a list", () => {
    expect(
      describePermissionRule({
        config_key: "algorithm",
        none_of: ["cisco-type7", "cisco-type8"],
        require: ["credentials:read"],
      }),
    ).toBe("credentials:read when algorithm is not cisco-type7 or cisco-type8");
  });

  it("joins several permissions", () => {
    expect(
      describePermissionRule({ ...base, equals: "git", require: ["a:b", "c:d"] }),
    ).toBe("a:b, c:d when source is git");
  });
});
