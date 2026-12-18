import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { SOURCE_CONFIG_KEY_BY_TYPE } from "./workflow-import";
import {
  IGNORED_ID_SETTINGS,
  REFERENCE_KINDS,
  SOURCE_REFERENCE_KINDS,
} from "./workflow-reference-kinds";

const REGISTRY_PATH = resolve(
  __dirname,
  "../../../../../../backend/workflow_steps/registry.yaml",
);

/** Every `- name: <x>_id` / `<x>_ids` configuration setting of the step registry. */
function registryIdSettings(): Set<string> {
  const text = readFileSync(REGISTRY_PATH, "utf8");
  const names = new Set<string>();
  for (const match of text.matchAll(/^\s*- name: (\w+_ids?)\s*$/gm)) {
    names.add(match[1]);
  }
  return names;
}

describe("reference kinds guard", () => {
  it("covers every id-valued setting of the step registry (or lists it as ignored)", () => {
    const known = new Set<string>([
      ...REFERENCE_KINDS.map((kind) => kind.configKey),
      ...IGNORED_ID_SETTINGS,
    ]);
    const missing = [...registryIdSettings()].filter((name) => !known.has(name));
    expect(missing).toEqual([]);
  });

  it("names no setting the registry does not have", () => {
    const inRegistry = registryIdSettings();
    const stale = [
      ...REFERENCE_KINDS.map((kind) => kind.configKey),
      ...IGNORED_ID_SETTINGS,
    ].filter((name) => name !== "credential_reference" && !inRegistry.has(name));
    expect(stale).toEqual([]);
  });

  it("has unique config keys", () => {
    const keys = REFERENCE_KINDS.map((kind) => kind.configKey);
    expect(new Set(keys).size).toBe(keys.length);
  });

  it("keeps the five source types the importer remaps today", () => {
    expect(SOURCE_REFERENCE_KINDS.map((kind) => kind.configKey)).toEqual(
      expect.arrayContaining([
        "nautobot_source_id",
        "mattermost_source_id",
        "batfish_source_id",
        "pyats_source_id",
        "ttp_source_id",
      ]),
    );
  });

  it("has an importer source type for every source kind, and no other", () => {
    expect(Object.values(SOURCE_CONFIG_KEY_BY_TYPE).sort()).toEqual(
      SOURCE_REFERENCE_KINDS.map((kind) => kind.configKey).sort(),
    );
  });
});
