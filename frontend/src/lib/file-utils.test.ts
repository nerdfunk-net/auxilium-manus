import { describe, expect, it } from "vitest";

import { fileNameFromDisposition, formatBytes } from "./file-utils";

describe("formatBytes", () => {
  it("formats bytes, kilobytes and megabytes", () => {
    expect(formatBytes(12)).toBe("12 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(1.5 * 1024 * 1024)).toBe("1.5 MB");
  });
});

describe("fileNameFromDisposition", () => {
  it("reads a quoted file name and falls back without a header", () => {
    expect(fileNameFromDisposition('attachment; filename="r1.cfg"; filename*=UTF-8\'\'r1.cfg', "x")).toBe("r1.cfg");
    expect(fileNameFromDisposition(null, "fallback.txt")).toBe("fallback.txt");
  });

  it("prefers the UTF-8 name over the ASCII fallback", () => {
    const header = "attachment; filename=\"Switch_1.cfg\"; filename*=UTF-8''Switch%201.cfg";
    expect(fileNameFromDisposition(header, "x")).toBe("Switch 1.cfg");
    expect(
      fileNameFromDisposition("attachment; filename=\"K_ln.cfg\"; filename*=UTF-8''K%C3%B6ln.cfg", "x"),
    ).toBe("Köln.cfg");
  });

  it("falls back to the plain name when the extended one is malformed", () => {
    expect(fileNameFromDisposition("attachment; filename=\"a.cfg\"; filename*=UTF-8''%E0%A4%A", "x")).toBe(
      "a.cfg",
    );
  });
});
