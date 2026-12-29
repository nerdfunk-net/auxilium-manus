"use client";

import { useEffect } from "react";

export interface UseWorkflowKeyboardShortcutsOptions {
  onSave: () => void;
  onSaveAs: () => void;
  onOpen: () => void;
  onUndo: () => void;
  onRedo: () => void;
}

const OWN_UNDO_SELECTOR =
  'input, textarea, select, [contenteditable="true"], [role="textbox"], .monaco-editor';
const DIALOG_SELECTOR = '[role="dialog"], [role="alertdialog"]';

/** Text fields keep their own undo, and nothing behind an open dialog should move. */
function undoBelongsElsewhere(target: EventTarget | null): boolean {
  if (target instanceof Element && target.closest(OWN_UNDO_SELECTOR)) return true;
  return document.querySelector(DIALOG_SELECTOR) !== null;
}

/**
 * Global save/save-as/open/undo/redo shortcuts (Ctrl or Cmd + S, Shift+S, O, Z, Shift+Z,
 * and Ctrl+Y). Bound on window so they fire regardless of which canvas
 * element has focus; preventDefault stops the browser's own save/open dialogs.
 */
export function useWorkflowKeyboardShortcuts({
  onSave,
  onSaveAs,
  onOpen,
  onUndo,
  onRedo,
}: UseWorkflowKeyboardShortcutsOptions) {
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!event.metaKey && !event.ctrlKey) return;

      switch (event.key.toLowerCase()) {
        case "s":
          event.preventDefault();
          if (event.shiftKey) {
            onSaveAs();
          } else {
            onSave();
          }
          break;
        case "o":
          event.preventDefault();
          onOpen();
          break;
        case "z":
          if (undoBelongsElsewhere(event.target)) return;
          event.preventDefault();
          if (event.shiftKey) {
            onRedo();
          } else {
            onUndo();
          }
          break;
        case "y":
          // Cmd+Y is the browser's history on macOS.
          if (!event.ctrlKey || undoBelongsElsewhere(event.target)) return;
          event.preventDefault();
          onRedo();
          break;
        default:
          break;
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onSave, onSaveAs, onOpen, onUndo, onRedo]);
}
