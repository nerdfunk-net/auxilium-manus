import { describe, expect, it } from "vitest";

import { coerceCustomFields } from "./custom-field-coercion";
import type { CustomFieldSpec, CustomFieldValueType } from "./types";

const FIELDS = [
  { name: "flag", label: "Flag", type: "boolean" },
  { name: "count", label: "Count", type: "integer" },
  { name: "doc", label: "Doc", type: "json" },
  { name: "zones", label: "Zones", type: "multi-select" },
  { name: "note", label: "Note", type: "text" },
];

function ticked(value: CustomFieldValueType): CustomFieldSpec {
  return { enabled: true, value };
}

describe("coerceCustomFields", () => {
  it("writes each value with the type of its field", () => {
    const result = coerceCustomFields(
      {
        flag: ticked("False"),
        count: ticked("0"),
        doc: ticked('{"a": [1]}'),
        zones: ticked("dmz, lan;edge"),
        note: ticked("a, b"),
      },
      FIELDS,
      {},
    );
    expect(result.errors).toEqual([]);
    expect(result.fields).toEqual({
      flag: ticked(false),
      count: ticked(0),
      doc: ticked({ a: [1] }),
      zones: ticked(["dmz", "lan", "edge"]),
      note: ticked("a, b"),
    });
  });

  it("names every ticked value that does not fit its field", () => {
    const result = coerceCustomFields(
      { flag: ticked("yes"), count: ticked("1.5"), doc: ticked("{broken") },
      FIELDS,
      {},
    );
    expect(result.errors).toEqual([
      "Flag must be true or false.",
      "Count must be a whole number.",
      "Doc must be valid JSON.",
    ]);
  });

  it("leaves unticked, empty and unchanged JSON text values alone", () => {
    const saved = { doc: ticked("hello") };
    const fields = { ...saved, flag: { enabled: false, value: "yes" }, count: ticked("") };
    const result = coerceCustomFields(fields, FIELDS, saved);
    expect(result.errors).toEqual([]);
    expect(result.fields).toEqual(fields);
  });

  it("passes the redaction placeholder through for the server to restore", () => {
    const fields = { count: ticked("***REDACTED***"), flag: ticked("***REDACTED***") };
    const result = coerceCustomFields(fields, FIELDS, {});
    expect(result.errors).toEqual([]);
    expect(result.fields).toEqual(fields);
  });
});
