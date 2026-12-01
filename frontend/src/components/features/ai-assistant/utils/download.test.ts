import { describe, expect, it } from "vitest";

import { slugify } from "./download";

describe("slugify", () => {
  it("keeps lower-case letters and digits joined by single dashes", () => {
    expect(slugify("  LAB Core_01 / Berlin ", "device")).toBe(
      "lab-core-01-berlin",
    );
  });

  it("drops leading and trailing separators", () => {
    expect(slugify("--sw1--", "device")).toBe("sw1");
  });

  it("falls back when nothing safe is left", () => {
    expect(slugify(" ../ ", "device")).toBe("device");
    expect(slugify("", "file")).toBe("file");
  });
});
