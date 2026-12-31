"use client";

import { useEffect } from "react";

interface FileShortcuts {
  onSave: () => void;
  onSaveAs: () => void;
  onOpen: () => void;
}

/**
 * Ctrl or Cmd + S, Shift+S and O, as the File menu names them. Bound on window so they work
 * wherever the focus is; preventDefault stops the browser's own save and open dialogs.
 */
export function useFileShortcuts({ onSave, onSaveAs, onOpen }: FileShortcuts) {
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!event.metaKey && !event.ctrlKey) return;
      const key = event.key.toLowerCase();
      if (key !== "s" && key !== "o") return;
      event.preventDefault();
      if (key === "o") onOpen();
      else if (event.shiftKey) onSaveAs();
      else onSave();
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onSave, onSaveAs, onOpen]);
}
