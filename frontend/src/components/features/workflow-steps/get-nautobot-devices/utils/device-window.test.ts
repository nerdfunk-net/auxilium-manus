import { describe, expect, it } from "vitest";

import {
  applyDeviceWindow,
  compareCodePoints,
  hasWindow,
  NO_WINDOW,
  parseDeviceWindow,
  parseWindowValue,
} from "./device-window";

const dev = (id: string, name: string | null = id) => ({ id, name });
const UNSORTED = ["d", "a", "e", "c", "b"].map((name) => dev(name));
const names = (devices: readonly { id: string }[]) => devices.map((d) => d.id);

describe("parseDeviceWindow", () => {
  it("treats missing and blank values as no window", () => {
    for (const config of [{}, { limit: "", offset: " " }, { limit: null, offset: null }]) {
      expect(parseDeviceWindow(config)).toEqual({ ok: true, window: NO_WINDOW });
    }
  });

  it("reads numbers and numeric strings", () => {
    expect(parseDeviceWindow({ limit: 5, offset: "10" })).toEqual({
      ok: true,
      window: { limit: 5, offset: 10 },
    });
  });

  it("reports values the run rejects instead of dropping them (R-02)", () => {
    for (const config of [
      { limit: 0 },
      { offset: -1 },
      { limit: 1.5 },
      { limit: true },
      { limit: "5e" },
      { limit: "-" },
    ]) {
      expect(parseDeviceWindow(config).ok).toBe(false);
    }
    expect(parseDeviceWindow({ limit: 0, offset: -1 })).toEqual({
      ok: false,
      errors: [
        "Limit must be a whole number of at least 1.",
        "Offset must be a whole number of at least 0.",
      ],
    });
  });
});

describe("parseWindowValue matches Python int() / parse_int_flag (R-03)", () => {
  it.each([
    ["1_000", 1000],
    [" +08 ", 8],
    ["2", 2],
    [2.0, 2],
  ])("accepts %j as %d", (raw, expected) => {
    expect(parseWindowValue(raw, 0)).toEqual({ ok: true, value: expected });
  });

  it.each(["2.0", "2e1", "1__0", "_1", "0x10", "abc"])("rejects %j", (raw) => {
    expect(parseWindowValue(raw, 0)).toEqual({ ok: false });
  });
});

describe("applyDeviceWindow", () => {
  it("returns the list untouched without a window", () => {
    expect(hasWindow(NO_WINDOW)).toBe(false);
    expect(applyDeviceWindow(UNSORTED, NO_WINDOW)).toBe(UNSORTED);
  });

  it("sorts by name before taking the slice", () => {
    expect(names(applyDeviceWindow(UNSORTED, { limit: 2, offset: 0 }))).toEqual(["a", "b"]);
    expect(names(applyDeviceWindow(UNSORTED, { limit: 2, offset: 1 }))).toEqual(["b", "c"]);
    expect(names(applyDeviceWindow(UNSORTED, { limit: null, offset: 3 }))).toEqual(["d", "e"]);
  });

  it("selects nothing past the end", () => {
    expect(applyDeviceWindow(UNSORTED, { limit: 5, offset: 10 })).toEqual([]);
  });

  it("orders missing names first and ties by id, like the backend", () => {
    const devices = [dev("z", "same"), dev("y", null), dev("x", "same")];
    expect(names(applyDeviceWindow(devices, { limit: 3, offset: 0 }))).toEqual(["y", "x", "z"]);
  });

  it("uses code-point order (uppercase before lowercase), like Python", () => {
    const devices = [dev("1", "b"), dev("2", "B"), dev("3", "a")];
    expect(names(applyDeviceWindow(devices, { limit: 3, offset: 0 }))).toEqual(["2", "3", "1"]);
  });

  it("orders a name outside the BMP after U+E000, like Python (R-03)", () => {
    expect(compareCodePoints("", "\u{1F600}")).toBeLessThan(0);
    const devices = [dev("emoji", "\u{1F600}"), dev("private", "")];
    expect(names(applyDeviceWindow(devices, { limit: 2, offset: 0 }))).toEqual([
      "private",
      "emoji",
    ]);
  });

  it("does not mutate the input", () => {
    const input = [...UNSORTED];
    applyDeviceWindow(input, { limit: 2, offset: 0 });
    expect(names(input)).toEqual(["d", "a", "e", "c", "b"]);
  });
});
