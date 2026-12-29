import { describe, expect, it } from "vitest";

import {
  countConfiguredFields,
  customFieldsToConfig,
  parseAttributesConfig,
} from "./set-default-attributes-config";

describe("set-default-attributes config", () => {
  it("splits a tag string saved by the older free-text field", () => {
    const parsed = parseAttributesConfig({
      attributes: { tags: { enabled: true, value: "prod, lab;edge" } },
    });
    expect(parsed.tags).toEqual({ enabled: true, value: ["prod", "lab", "edge"] });
  });

  it("keeps tag lists and multi-select values as lists", () => {
    const parsed = parseAttributesConfig({
      attributes: {
        tags: { enabled: true, value: ["a, b"] },
        custom_fields: { zones: { enabled: true, value: ["dmz", "lan"] } },
      },
    });
    expect(parsed.tags.value).toEqual(["a, b"]);
    expect(parsed.custom_fields.zones.value).toEqual(["dmz", "lan"]);
    expect(countConfiguredFields(parsed)).toBe(2);
  });

  it("keeps booleans, numbers and JSON values as saved", () => {
    const custom_fields = {
      flag: { enabled: true, value: false },
      count: { enabled: true, value: 0 },
      rules: { enabled: true, value: [{ level: "warn" }, 2] },
      doc: { enabled: true, value: { a: 1 } },
    };
    const parsed = parseAttributesConfig({ attributes: { custom_fields } });
    expect(parsed.custom_fields).toEqual(custom_fields);
    expect(countConfiguredFields(parsed)).toBe(4);
  });

  it("does not count an empty selection", () => {
    const parsed = parseAttributesConfig({
      attributes: {
        tags: { enabled: true, value: [] },
        custom_fields: { zones: { enabled: true, value: [] } },
      },
    });
    expect(countConfiguredFields(parsed)).toBe(0);
  });

  it("drops fields that were neither ticked nor filled", () => {
    expect(
      customFieldsToConfig({
        untouched: { enabled: false, value: "" },
        kept: { enabled: false, value: "x" },
        ticked: { enabled: true, value: "" },
      }),
    ).toEqual({
      kept: { enabled: false, value: "x" },
      ticked: { enabled: true, value: "" },
    });
  });
});

describe("tenant default", () => {
  it("is parsed and counted", () => {
    const attributes = parseAttributesConfig({
      attributes: { tenant: { enabled: true, value: "Acme" } },
    });
    expect(attributes.tenant.value).toBe("Acme");
    expect(countConfiguredFields(attributes)).toBe(1);
  });
});
