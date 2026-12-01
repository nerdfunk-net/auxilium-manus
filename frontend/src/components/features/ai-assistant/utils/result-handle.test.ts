import { describe, expect, it } from "vitest";

import { RESULT_HANDLE } from "./result-handle";

describe("RESULT_HANDLE", () => {
  it("accepts only the server's handle format", () => {
    expect(RESULT_HANDLE.test("res_0123456789ab")).toBe(true);
    expect(RESULT_HANDLE.test("res_ZZ")).toBe(false);
    expect(RESULT_HANDLE.test("../res_0123456789ab")).toBe(false);
    expect(RESULT_HANDLE.test("res_0123456789abc")).toBe(false);
  });
});
