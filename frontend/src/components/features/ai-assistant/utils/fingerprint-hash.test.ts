import { describe, expect, it } from "vitest";

import { hashText } from "./fingerprint-hash";

describe("hashText", () => {
  it("is the length and the djb2 hash, stable between calls", () => {
    expect(hashText("")).toBe("0:5381");
    expect(hashText("a")).toBe("1:177670");
    expect(hashText("canvas")).toBe(hashText("canvas"));
  });

  it("tells different texts of the same length apart", () => {
    expect(hashText("ab")).not.toBe(hashText("ba"));
  });
});
