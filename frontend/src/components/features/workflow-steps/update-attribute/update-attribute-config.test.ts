import { describe, expect, it } from "vitest";

import {
  buildUpdateAttributeConfig,
  parseUpdateAttributeConfig,
  summarizeAttributeUpdate,
} from "./update-attribute-config";

describe("timestamp mode config", () => {
  it("keeps the timestamp options through a parse and build round trip", () => {
    const config = {
      attributes: [
        {
          id: "a1",
          mode: "timestamp",
          destination_path: "custom.warranty_end",
          source_path: "csv.warranty_end",
          output_format: "%d.%m.%Y",
          input_formats: ["%m/%d/%Y"],
          dayfirst: false,
          yearfirst: true,
          on_unparseable: "fail",
        },
      ],
    };

    const parsed = parseUpdateAttributeConfig(config);
    const rebuilt = buildUpdateAttributeConfig(config, {
      attributes: parsed.attributes,
    });
    const [attribute] =
      (rebuilt.attributes as Array<Record<string, unknown>>) ?? [];

    expect(attribute).toMatchObject({
      mode: "timestamp",
      output_format: "%d.%m.%Y",
      input_formats: ["%m/%d/%Y"],
      dayfirst: false,
      yearfirst: true,
      on_unparseable: "fail",
    });
  });

  it("falls back to the defaults for an entry without timestamp options", () => {
    const parsed = parseUpdateAttributeConfig({
      attributes: [
        {
          mode: "timestamp",
          destination_path: "custom.x",
          source_path: "csv.x",
        },
      ],
    });

    expect(parsed.attributes[0]).toMatchObject({
      mode: "timestamp",
      output_format: "%Y-%m-%d",
      input_formats: [],
      dayfirst: true,
      yearfirst: false,
      on_unparseable: "skip",
    });
  });

  it("ignores values of the wrong type", () => {
    const parsed = parseUpdateAttributeConfig({
      attributes: [
        {
          mode: "timestamp",
          output_format: 5,
          input_formats: ["%d/%m/%Y", 7],
          dayfirst: "maybe",
          on_unparseable: "explode",
        },
      ],
    });

    expect(parsed.attributes[0]).toMatchObject({
      output_format: "%Y-%m-%d",
      input_formats: ["%d/%m/%Y"],
      dayfirst: true,
      on_unparseable: "skip",
    });
  });

  it("reads string booleans the way the backend does", () => {
    const parsed = parseUpdateAttributeConfig({
      attributes: [
        { mode: "timestamp", dayfirst: "false", yearfirst: "yes" },
        { mode: "timestamp", dayfirst: "0", yearfirst: 1 },
      ],
    });

    expect(parsed.attributes[0]).toMatchObject({
      dayfirst: false,
      yearfirst: true,
    });
    expect(parsed.attributes[1]).toMatchObject({
      dayfirst: false,
      yearfirst: true,
    });
  });

  it("summarises an entry with its source, destination and format", () => {
    const [attribute] = parseUpdateAttributeConfig({
      attributes: [
        {
          mode: "timestamp",
          source_path: "csv.end",
          destination_path: "custom.end",
          output_format: "%Y-%m-%d",
        },
      ],
    }).attributes;

    expect(summarizeAttributeUpdate(attribute)).toBe(
      "csv.end → custom.end (%Y-%m-%d)",
    );
  });
});
