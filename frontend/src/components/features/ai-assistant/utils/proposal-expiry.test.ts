import { afterEach, describe, expect, it, vi } from "vitest";

import { isExpired, PROPOSAL_EXPIRED_TEXT } from "./proposal-expiry";

describe("isExpired", () => {
  afterEach(() => vi.useRealTimers());

  it("is false before the expiry second and true from it on", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(1_000_000 * 1000));
    expect(isExpired(1_000_001)).toBe(false);
    expect(isExpired(1_000_000)).toBe(true);
    expect(isExpired(999_999)).toBe(true);
  });

  it("keeps the sentence the cards show", () => {
    expect(PROPOSAL_EXPIRED_TEXT).toBe(
      "This proposal expired. Ask the assistant again.",
    );
  });
});
