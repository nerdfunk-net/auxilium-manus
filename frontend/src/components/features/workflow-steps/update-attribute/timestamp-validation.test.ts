import { describe, expect, it } from "vitest";

import {
  parseBoolFlag,
  validateInputFormats,
  validateNowSource,
  validateOutputFormat,
} from "./timestamp-validation";

describe("validateOutputFormat", () => {
  it("accepts real strftime formats", () => {
    for (const format of [
      "%Y-%m-%d",
      "%d.%m.%Y %H:%M",
      "Due %d.%m.%Y (100%%)",
      " %F ",
    ]) {
      expect(validateOutputFormat(format)).toBeNull();
    }
  });

  it("refuses formats without a real directive", () => {
    for (const format of [
      "",
      "   ",
      "date",
      "%",
      "%Q",
      "done: 100%",
      "%%",
      "%n",
      "%t",
      "%Y%n%d",
      "%Y-%m-%d%",
    ]) {
      expect(validateOutputFormat(format), format).not.toBeNull();
    }
  });

  it("refuses an overlong format", () => {
    expect(validateOutputFormat("%Y".repeat(101))).toMatch(/longer than 200/);
  });
});

describe("validateNowSource", () => {
  it("leaves attribute paths and valid now() expressions alone", () => {
    for (const source of [
      "device.name",
      "custom.now()",
      "nowhere",
      "now()",
      " NOW ( ) ",
      "now() + 30d",
      "now()-1w",
      "now() + 1y - 2d",
      "now() + 90min",
    ]) {
      expect(validateNowSource(source), source).toBeNull();
    }
  });

  it("reports a malformed now() expression", () => {
    for (const source of [
      "now(1)",
      "now() 30d",
      "now() +",
      "now() + 5x",
      "now() + d",
      "now(",
      "now()x",
      "now() + 100001d",
    ]) {
      expect(validateNowSource(source), source).not.toBeNull();
    }
  });
});

describe("validateInputFormats", () => {
  it("accepts strptime formats", () => {
    expect(validateInputFormats(["%d/%m/%Y", "%m/%d/%Y"])).toBeNull();
  });

  it("refuses too many, too long, or code-free formats", () => {
    expect(validateInputFormats(Array(21).fill("%d"))).toMatch(/at most/);
    expect(validateInputFormats(["%d".repeat(101)])).toMatch(/longer than/);
    expect(validateInputFormats(["plain"])).toMatch(/strptime/);
  });
});

describe("parseBoolFlag", () => {
  it("reads the forms the backend reads", () => {
    expect(parseBoolFlag(false, true)).toBe(false);
    expect(parseBoolFlag("false", true)).toBe(false);
    expect(parseBoolFlag("No", true)).toBe(false);
    expect(parseBoolFlag("0", true)).toBe(false);
    expect(parseBoolFlag(0, true)).toBe(false);
    expect(parseBoolFlag("yes", false)).toBe(true);
    expect(parseBoolFlag(1, false)).toBe(true);
  });

  it("keeps the default for anything else", () => {
    expect(parseBoolFlag("ture", true)).toBe(true);
    expect(parseBoolFlag(undefined, false)).toBe(false);
    expect(parseBoolFlag(null, true)).toBe(true);
  });
});
