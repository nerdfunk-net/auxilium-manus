"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { Dispatch, SetStateAction } from "react";

import type {
  CanvasGroup,
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "../types/workflow-canvas";
import {
  applyLayout,
  captureLayout,
  snapshotIds,
  withoutNodes,
  type LayoutArrays,
  type LayoutSnapshot,
} from "../utils/layout-snapshot";

export const LAYOUT_HISTORY_LIMIT = 50;
const MERGE_WINDOW_MS = 700;

function changes(snapshot: LayoutSnapshot, current: LayoutArrays): boolean {
  const next = applyLayout(snapshot, current);
  return (
    next.nodes !== current.nodes || next.edges !== current.edges || next.groups !== current.groups
  );
}

export interface UseLayoutHistoryOptions {
  allNodes: PersistedCanvasNode[];
  allEdges: WorkflowCanvasEdge[];
  groups: CanvasGroup[];
  setAllNodes: Dispatch<SetStateAction<PersistedCanvasNode[]>>;
  setAllEdges: Dispatch<SetStateAction<WorkflowCanvasEdge[]>>;
  setGroups: Dispatch<SetStateAction<CanvasGroup[]>>;
  markDirty: () => void;
}

/**
 * Undo/redo of the canvas layout only (see utils/layout-snapshot.ts). Callers `record()`
 * right before they move something.
 */
export function useLayoutHistory({
  allNodes,
  allEdges,
  groups,
  setAllNodes,
  setAllEdges,
  setGroups,
  markDirty,
}: UseLayoutHistoryOptions) {
  const pastRef = useRef<LayoutSnapshot[]>([]);
  const futureRef = useRef<LayoutSnapshot[]>([]);
  const [depth, setDepth] = useState({ past: 0, future: 0 });

  // Read through a ref: record() is also called from listeners registered in an earlier render.
  const arraysRef = useRef({ nodes: allNodes, edges: allEdges, groups });
  useLayoutEffect(() => {
    arraysRef.current = { nodes: allNodes, edges: allEdges, groups };
  }, [allNodes, allEdges, groups]);

  const publishDepth = useCallback(() => {
    setDepth({ past: pastRef.current.length, future: futureRef.current.length });
  }, []);

  // An entry becomes history only once something actually differs from it, so an action that
  // turns out to move nothing neither adds an undo step nor drops the redo ones.
  const pendingRef = useRef<LayoutSnapshot | null>(null);
  const mergeRef = useRef<{ key: string; at: number } | null>(null);

  const commitPending = useCallback(() => {
    const pending = pendingRef.current;
    if (!pending || !changes(pending, arraysRef.current)) return;
    pendingRef.current = null;
    pastRef.current = [...pastRef.current, pending].slice(-LAYOUT_HISTORY_LIMIT);
    futureRef.current = [];
    publishDepth();
  }, [publishDepth]);

  // A layout effect, so no input event can fall between the canvas write and the commit.
  useLayoutEffect(commitPending, [allNodes, allEdges, groups, commitPending]);

  // Bumped by every recorded or undone change, so slow work can tell it was overtaken.
  const revisionRef = useRef(0);
  const getRevision = useCallback(() => revisionRef.current, []);

  /**
   * Call right before moving `ids`. Calls with the same `mergeKey` in quick succession
   * (a held arrow key) become one entry.
   */
  const record = useCallback((ids: Iterable<string>, mergeKey?: string) => {
    revisionRef.current += 1;
    const now = Date.now();
    const last = mergeRef.current;
    mergeRef.current = mergeKey ? { key: mergeKey, at: now } : null;
    if (mergeKey && last?.key === mergeKey && now - last.at <= MERGE_WINDOW_MS) return;
    pendingRef.current = captureLayout(arraysRef.current, new Set(ids));
  }, []);

  /** Drops nodes whose group membership changed: their old position belongs to another view. */
  const forget = useCallback(
    (nodeIds: readonly string[]) => {
      const strip = (entries: LayoutSnapshot[]) =>
        entries.flatMap((entry) => withoutNodes(entry, nodeIds) ?? []);
      pastRef.current = strip(pastRef.current);
      futureRef.current = strip(futureRef.current);
      pendingRef.current = pendingRef.current && withoutNodes(pendingRef.current, nodeIds);
      mergeRef.current = null;
      publishDepth();
    },
    [publishDepth],
  );

  const clear = useCallback(() => {
    pastRef.current = [];
    futureRef.current = [];
    pendingRef.current = null;
    mergeRef.current = null;
    publishDepth();
  }, [publishDepth]);

  // Undoing under a held mouse button would fight the running drag or resize.
  const pointerDownRef = useRef(false);
  useEffect(() => {
    const down = () => {
      pointerDownRef.current = true;
    };
    const up = () => {
      pointerDownRef.current = false;
    };
    const released = ["pointerup", "pointercancel", "contextmenu", "blur"];
    window.addEventListener("pointerdown", down, true);
    released.forEach((type) => window.addEventListener(type, up, true));
    return () => {
      window.removeEventListener("pointerdown", down, true);
      released.forEach((type) => window.removeEventListener(type, up, true));
    };
  }, []);

  const step = useCallback(
    (from: typeof pastRef, to: typeof pastRef) => {
      if (pointerDownRef.current) return;
      commitPending();
      mergeRef.current = null;
      const current = arraysRef.current;
      // Entries that would change nothing (a moved item was deleted since) are skipped.
      while (from.current.length > 0) {
        const snapshot = from.current[from.current.length - 1];
        from.current = from.current.slice(0, -1);
        if (!changes(snapshot, current)) continue;
        const next = applyLayout(snapshot, current);
        // A record that never moved anything must not be committed against this result.
        pendingRef.current = null;
        revisionRef.current += 1;
        to.current = [...to.current, captureLayout(current, snapshotIds(snapshot))];
        arraysRef.current = next;
        setAllNodes(next.nodes);
        setAllEdges(next.edges);
        setGroups(next.groups);
        markDirty();
        break;
      }
      publishDepth();
    },
    [setAllNodes, setAllEdges, setGroups, markDirty, publishDepth, commitPending],
  );

  const undo = useCallback(() => step(pastRef, futureRef), [step]);
  const redo = useCallback(() => step(futureRef, pastRef), [step]);

  const canUndo = depth.past > 0;
  const canRedo = depth.future > 0;

  return useMemo(
    () => ({ record, forget, clear, undo, redo, canUndo, canRedo, getRevision }),
    [record, forget, clear, undo, redo, canUndo, canRedo, getRevision],
  );
}

export type LayoutHistory = ReturnType<typeof useLayoutHistory>;
