import { describe, expect, it } from "vitest";

import { fontStackFor, LABEL_FONT_STACKS } from "../types/workflow-canvas";
import { toPickerHex } from "./decoration-config";
import { NOTE_LIMITS, normalizeNoteConfig } from "./note-config";

describe("normalizeNoteConfig", () => {
  it("returns the defaults for a missing config", () => {
    expect(normalizeNoteConfig(undefined)).toMatchObject({
      font_size: 14,
      font_family: "sans",
      width: 280,
      height: 180,
    });
  });

  it("clamps huge and tiny saved sizes", () => {
    const note = normalizeNoteConfig({ font_size: 1e7, width: 1e21, height: -5 });
    expect(note.font_size).toBe(NOTE_LIMITS.fontSize.max);
    expect(note.width).toBe(NOTE_LIMITS.width.max);
    expect(note.height).toBe(NOTE_LIMITS.height.min);
  });

  it("falls back for non-finite or non-numeric sizes", () => {
    const note = normalizeNoteConfig({ font_size: Infinity, width: "900", height: NaN });
    expect(note).toMatchObject({ font_size: 14, width: 280, height: 180 });
  });

  it("keeps only known font families", () => {
    expect(normalizeNoteConfig({ font_family: "serif" }).font_family).toBe("serif");
    expect(normalizeNoteConfig({ font_family: "constructor" }).font_family).toBe("sans");
    expect(normalizeNoteConfig({ font_family: "toString" }).font_family).toBe("sans");
  });
});

describe("fontStackFor", () => {
  it("ignores inherited object keys", () => {
    expect(fontStackFor("constructor")).toBe(LABEL_FONT_STACKS.sans);
    expect(fontStackFor("__proto__")).toBe(LABEL_FONT_STACKS.sans);
    expect(fontStackFor(42)).toBe(LABEL_FONT_STACKS.sans);
    expect(fontStackFor("mono")).toBe(LABEL_FONT_STACKS.mono);
  });
});

describe("toPickerHex", () => {
  it("accepts #rrggbb and folds case", () => {
    expect(toPickerHex("#FEF9C3")).toBe("#fef9c3");
  });

  it("expands #rgb", () => {
    expect(toPickerHex("#fA0")).toBe("#ffaa00");
  });

  it("rejects values a color input cannot hold", () => {
    for (const value of ["red", "#f", "#ff00", "#gggggg", ""]) {
      expect(toPickerHex(value)).toBeNull();
    }
  });
});
