import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useWorkflowKeyboardShortcuts } from "./use-workflow-keyboard-shortcuts";

const handlers = {
  onSave: vi.fn(),
  onSaveAs: vi.fn(),
  onOpen: vi.fn(),
  onUndo: vi.fn(),
  onRedo: vi.fn(),
};

function press(key: string, init: KeyboardEventInit = {}, target: Element = document.body) {
  target.dispatchEvent(
    new KeyboardEvent("keydown", { key, metaKey: true, bubbles: true, cancelable: true, ...init }),
  );
}

describe("useWorkflowKeyboardShortcuts undo/redo", () => {
  let unmount: () => void;

  beforeEach(() => {
    vi.clearAllMocks();
    ({ unmount } = renderHook(() => useWorkflowKeyboardShortcuts(handlers)));
  });
  afterEach(() => {
    unmount();
    document.body.innerHTML = "";
  });

  it("undoes on Cmd+Z and redoes on Shift+Cmd+Z and Ctrl+Y", () => {
    press("z");
    expect(handlers.onUndo).toHaveBeenCalledTimes(1);
    press("Z", { shiftKey: true });
    press("y", { metaKey: false, ctrlKey: true });
    expect(handlers.onRedo).toHaveBeenCalledTimes(2);
  });

  it("undoes on Ctrl+Z", () => {
    press("z", { metaKey: false, ctrlKey: true });
    expect(handlers.onUndo).toHaveBeenCalledTimes(1);
  });

  it("leaves Cmd+Y to the browser", () => {
    press("y");
    expect(handlers.onRedo).not.toHaveBeenCalled();
  });

  it("leaves undo to a text field", () => {
    const input = document.body.appendChild(document.createElement("input"));
    press("z", {}, input);
    expect(handlers.onUndo).not.toHaveBeenCalled();
  });

  it("does nothing while a dialog is open", () => {
    const dialog = document.body.appendChild(document.createElement("div"));
    dialog.setAttribute("role", "dialog");
    press("z");
    expect(handlers.onUndo).not.toHaveBeenCalled();
  });
});
