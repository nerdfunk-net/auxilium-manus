import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { layoutForProposal, useLayoutAfterApply } from "./use-layout-after-apply";

const step = { type: "workflowNode" };
const note = { type: "noteNode" };

describe("layoutForProposal", () => {
  it("uses Snake for a canvas without steps", () => {
    expect(layoutForProposal(undefined, [note])).toBe("snake");
  });

  it("leaves an arranged canvas alone", () => {
    expect(layoutForProposal(undefined, [step])).toBeNull();
  });

  it("prefers the layout asked for in the chat", () => {
    expect(layoutForProposal("top-down", [step])).toBe("top-down");
    expect(layoutForProposal("auto", [])).toBe("auto");
  });
});

describe("useLayoutAfterApply", () => {
  it("runs once, with the layout function of the next render", () => {
    const before = vi.fn();
    const after = vi.fn();
    const { result, rerender } = renderHook(({ run }) => useLayoutAfterApply(run), {
      initialProps: { run: before },
    });

    result.current("snake");
    rerender({ run: after });
    rerender({ run: vi.fn() });

    expect(before).not.toHaveBeenCalled();
    expect(after).toHaveBeenCalledExactlyOnceWith(null, "snake");
  });

  it("does nothing without a layout", () => {
    const run = vi.fn();
    const { result, rerender } = renderHook(({ fn }) => useLayoutAfterApply(fn), {
      initialProps: { fn: vi.fn() },
    });
    result.current(null);
    rerender({ fn: run });
    expect(run).not.toHaveBeenCalled();
  });
});
