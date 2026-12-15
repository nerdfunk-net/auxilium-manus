import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { useResizableWidth, type ResizableWidthOptions } from "./use-resizable-width";

const KEY = "test.panel.width";
const base: ResizableWidthOptions = {
  storageKey: KEY,
  defaultWidth: 300,
  minWidth: 200,
  maxWidth: 500,
  handleEdge: "right",
};

function keyEvent(key: string) {
  return { key, preventDefault: () => undefined } as unknown as React.KeyboardEvent<HTMLDivElement>;
}

describe("useResizableWidth", () => {
  beforeEach(() => {
    window.localStorage.clear();
    Object.defineProperty(window, "innerWidth", { value: 2000, configurable: true });
  });
  afterEach(() => window.localStorage.clear());

  it("starts at the default and restores a stored width, clamped", () => {
    expect(renderHook(() => useResizableWidth(base)).result.current.width).toBe(300);
    window.localStorage.setItem(KEY, "9999");
    expect(renderHook(() => useResizableWidth(base)).result.current.width).toBe(500);
  });

  it("grows with ArrowRight for a handle on the right edge and remembers it", () => {
    const { result } = renderHook(() => useResizableWidth(base));
    act(() => result.current.separatorProps.onKeyDown(keyEvent("ArrowRight")));
    expect(result.current.width).toBe(324);
    expect(window.localStorage.getItem(KEY)).toBe("324");
  });

  it("grows with ArrowLeft for a handle on the left edge, never below the minimum", () => {
    const { result } = renderHook(() => useResizableWidth({ ...base, handleEdge: "left" }));
    act(() => result.current.separatorProps.onKeyDown(keyEvent("ArrowLeft")));
    expect(result.current.width).toBe(324);
    for (let i = 0; i < 20; i += 1) {
      act(() => result.current.separatorProps.onKeyDown(keyEvent("ArrowRight")));
    }
    expect(result.current.width).toBe(200);
  });
});
