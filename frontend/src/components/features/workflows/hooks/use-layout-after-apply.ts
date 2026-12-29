"use client";

import { useCallback, useEffect, useRef } from "react";

import type { AutoLayoutStrategy } from "../utils/auto-layout";

/** The layout to run after an AI proposal: the one asked for, else Snake for a new workflow. */
export function layoutForProposal(
  requested: undefined,
  currentNodes: { type?: string }[],
): "snake" | null;
export function layoutForProposal(
  requested: AutoLayoutStrategy | undefined,
  currentNodes: { type?: string }[],
): AutoLayoutStrategy | null;
export function layoutForProposal(
  requested: AutoLayoutStrategy | undefined,
  currentNodes: { type?: string }[],
): AutoLayoutStrategy | null {
  if (requested) return requested;
  const hasSteps = currentNodes.some((n) => n.type === "workflowNode" || n.type === "funnelNode");
  return hasSteps ? null : "snake";
}

/**
 * Lays the canvas out once the applied nodes are in state: `runLayout` closes over the nodes of
 * its render, so it has to be the one of the render after the apply.
 */
export function useLayoutAfterApply(
  runLayout: (nodeIds: null, strategy: AutoLayoutStrategy) => void,
) {
  const pending = useRef<AutoLayoutStrategy | null>(null);

  useEffect(() => {
    const strategy = pending.current;
    if (!strategy) return;
    pending.current = null;
    runLayout(null, strategy);
  }, [runLayout]);

  return useCallback((strategy: AutoLayoutStrategy | null) => {
    pending.current = strategy;
  }, []);
}
