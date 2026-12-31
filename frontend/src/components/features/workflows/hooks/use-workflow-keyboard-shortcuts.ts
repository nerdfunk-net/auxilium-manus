"use client";

import { useEffect } from "react";

import { useFileShortcuts } from "@/components/shared/saved-items/use-file-shortcuts";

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
 * Global save/save-as/open (the File menu's) and undo/redo shortcuts (Ctrl or Cmd + Z, Shift+Z,
 * and Ctrl+Y), bound on window so they fire regardless of which canvas element has focus.
 */
export function useWorkflowKeyboardShortcuts({
  onSave,
  onSaveAs,
  onOpen,
  onUndo,
  onRedo,
}: UseWorkflowKeyboardShortcutsOptions) {
  useFileShortcuts({ onSave, onSaveAs, onOpen });

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!event.metaKey && !event.ctrlKey) return;

      switch (event.key.toLowerCase()) {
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
  }, [onUndo, onRedo]);
}
