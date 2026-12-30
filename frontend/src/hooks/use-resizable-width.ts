"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

export interface ResizableWidthOptions {
  /** localStorage key; the width is remembered per browser. */
  storageKey: string;
  defaultWidth: number;
  minWidth: number;
  maxWidth: number;
  /** Which edge of the panel carries the drag handle: "left" for a right-hand panel. */
  handleEdge: "left" | "right";
  /** Pixels one arrow-key press moves the edge. */
  keyboardStep?: number;
  /** Width known to the server (from a cookie), used for the first render instead of the default. */
  initialWidth?: number;
}

const VIEWPORT_SHARE = 0.7;

function clampWidth(options: ResizableWidthOptions, width: number): number {
  const viewportMax =
    typeof window === "undefined" ? options.maxWidth : window.innerWidth * VIEWPORT_SHARE;
  return Math.round(
    Math.min(Math.max(width, options.minWidth), Math.min(options.maxWidth, viewportMax)),
  );
}

function readStoredWidth(options: ResizableWidthOptions): number {
  try {
    const stored = Number(window.localStorage.getItem(options.storageKey));
    return Number.isFinite(stored) && stored > 0
      ? clampWidth(options, stored)
      : (options.initialWidth ?? options.defaultWidth);
  } catch {
    return options.initialWidth ?? options.defaultWidth;
  }
}

function storeWidth(storageKey: string, width: number): void {
  try {
    window.localStorage.setItem(storageKey, String(width));
  } catch {
    // Storage can be blocked; the width then only lasts for this page view.
  }
}

/**
 * Width of a side panel with a drag handle on one edge (pointer or arrow keys). Spread
 * `separatorProps` on the handle element. The first render always uses `defaultWidth` (the server
 * cannot read localStorage, and hydration keeps the server markup) unless `initialWidth` is given;
 * the stored width is applied right after mount.
 */
export function useResizableWidth(options: ResizableWidthOptions) {
  const { storageKey, handleEdge, keyboardStep = 24 } = options;
  const { defaultWidth, minWidth, maxWidth, initialWidth } = options;
  // No viewport clamp here: the server has no window, and both renders must match.
  const [width, setWidth] = useState(() =>
    initialWidth ? Math.min(Math.max(initialWidth, minWidth), maxWidth) : defaultWidth,
  );
  const widthRef = useRef(width);
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null);
  // +1 when dragging right makes the panel wider (handle on its right edge).
  const direction = handleEdge === "right" ? 1 : -1;

  useEffect(() => {
    const stored = readStoredWidth({
      storageKey,
      defaultWidth,
      minWidth,
      maxWidth,
      handleEdge,
      initialWidth,
    });
    widthRef.current = stored;
    // Restoring from localStorage can only happen after hydration, so it has to be an effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setWidth(stored);
  }, [defaultWidth, handleEdge, initialWidth, maxWidth, minWidth, storageKey]);

  const applyWidth = useCallback(
    (next: number) => {
      const clamped = clampWidth({ storageKey, defaultWidth, minWidth, maxWidth, handleEdge }, next);
      widthRef.current = clamped;
      setWidth(clamped);
    },
    [defaultWidth, handleEdge, maxWidth, minWidth, storageKey],
  );

  const onPointerDown = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = { startX: event.clientX, startWidth: widthRef.current };
  }, []);

  const onPointerMove = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const drag = dragRef.current;
      if (drag) applyWidth(drag.startWidth + direction * (event.clientX - drag.startX));
    },
    [applyWidth, direction],
  );

  const onPointerUp = useCallback(() => {
    if (dragRef.current) {
      dragRef.current = null;
      storeWidth(storageKey, widthRef.current);
    }
  }, [storageKey]);

  const onKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const toRight = event.key === "ArrowRight" ? 1 : -1;
      applyWidth(widthRef.current + direction * toRight * keyboardStep);
      storeWidth(storageKey, widthRef.current);
    },
    [applyWidth, direction, keyboardStep, storageKey],
  );

  const reset = useCallback(() => {
    applyWidth(defaultWidth);
    storeWidth(storageKey, widthRef.current);
  }, [applyWidth, defaultWidth, storageKey]);

  const separatorProps = useMemo(
    () => ({
      role: "separator" as const,
      "aria-orientation": "vertical" as const,
      "aria-valuemin": minWidth,
      "aria-valuemax": maxWidth,
      "aria-valuenow": width,
      tabIndex: 0,
      onPointerDown,
      onPointerMove,
      onPointerUp,
      onPointerCancel: onPointerUp,
      onKeyDown,
    }),
    [maxWidth, minWidth, onKeyDown, onPointerDown, onPointerMove, onPointerUp, width],
  );

  return useMemo(() => ({ width, separatorProps, reset }), [width, separatorProps, reset]);
}
