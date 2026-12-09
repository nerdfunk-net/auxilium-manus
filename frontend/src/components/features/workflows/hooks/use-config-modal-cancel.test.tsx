import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it } from "vitest";

import type { CanvasGroup, PersistedCanvasNode } from "../types/workflow-canvas";
import type { StaticAttributeDef } from "../types/workflow-persistence";
import { groupNodeId } from "../utils/canvas-group-projection";
import { useConfigModalCancel } from "./use-config-modal-cancel";
import { useWorkflowBuilderStore } from "./use-workflow-builder-store";

function node(id: string, data: Record<string, unknown> = {}): PersistedCanvasNode {
  return {
    id,
    type: "workflow",
    position: { x: 0, y: 0 },
    data: { kind: "route-on-attribute", title: "Route", pluginConfig: { a: 1 }, ...data },
  } as unknown as PersistedCanvasNode;
}

const GROUP = { id: "g1", title: "Group" } as unknown as CanvasGroup;
const ATTRS: StaticAttributeDef[] = [];

function setup(openId: string | null, initial = [node("n1")]) {
  const view = renderHook(
    ({ id }: { id: string | null }) => {
      const [allNodes, setAllNodes] = useState(initial);
      const [groups, setGroups] = useState<CanvasGroup[]>([GROUP]);
      const [staticAttributes, setStaticAttributes] = useState(ATTRS);
      const api = useConfigModalCancel(id, {
        allNodes, groups, staticAttributes, setAllNodes, setGroups, setStaticAttributes,
      });
      return { ...api, allNodes, groups, staticAttributes, setAllNodes, setGroups, setStaticAttributes };
    },
    { initialProps: { id: openId } },
  );
  return view;
}

const edit = (r: ReturnType<typeof setup>["result"], config: Record<string, unknown>) =>
  act(() => {
    r.current.setAllNodes((c) =>
      c.map((n) => ({ ...n, data: { ...n.data, pluginConfig: config, outcomes: [{ name: "x" }] } })),
    );
    useWorkflowBuilderStore.getState().markDirty();
  });

describe("useConfigModalCancel", () => {
  beforeEach(() => useWorkflowBuilderStore.setState({ isDirty: false }));

  it("restores the node (config and derived data) and a clean dirty flag", () => {
    const { result } = setup("n1");
    edit(result, { a: 2 });
    expect(result.current.allNodes[0].data.pluginConfig).toEqual({ a: 2 });
    act(() => result.current.cancel());
    expect(result.current.allNodes[0].data.pluginConfig).toEqual({ a: 1 });
    expect(result.current.allNodes[0].data.outcomes).toBeUndefined();
    expect(useWorkflowBuilderStore.getState().isDirty).toBe(false);
  });

  it("puts back the status label the canvas had when it was clean", () => {
    useWorkflowBuilderStore.setState({ isDirty: false, workflowStatus: "Saved" });
    const { result } = setup("n1");
    edit(result, { a: 2 });
    expect(useWorkflowBuilderStore.getState().workflowStatus).toBe("Draft");
    act(() => result.current.cancel());
    expect(useWorkflowBuilderStore.getState().workflowStatus).toBe("Saved");
  });

  it("keeps a canvas that was already dirty dirty", () => {
    useWorkflowBuilderStore.setState({ isDirty: true });
    const { result } = setup("n1");
    edit(result, { a: 2 });
    act(() => result.current.cancel());
    expect(useWorkflowBuilderStore.getState().isDirty).toBe(true);
  });

  it("does nothing when nothing changed", () => {
    const { result } = setup("n1");
    const before = result.current.allNodes;
    act(() => result.current.cancel());
    expect(result.current.allNodes).toBe(before);
    expect(useWorkflowBuilderStore.getState().isDirty).toBe(false);
  });

  it("restores static attributes and groups", () => {
    const { result } = setup(groupNodeId("g1"));
    act(() => {
      result.current.setStaticAttributes([{ name: "x" } as unknown as StaticAttributeDef]);
      result.current.setGroups((g) => g.map((x) => ({ ...x, title: "Renamed" })));
    });
    act(() => result.current.cancel());
    expect(result.current.staticAttributes).toEqual([]);
    expect(result.current.groups[0].title).toBe("Group");
  });

  it("keeps a seeded config as the baseline but still cancels later edits", () => {
    const { result } = setup("n1");
    act(() => {
      result.current.markSeeded();
      result.current.setAllNodes((c) =>
        c.map((n) => ({ ...n, data: { ...n.data, pluginConfig: { seeded: true } } })),
      );
      useWorkflowBuilderStore.getState().markDirty();
    });
    edit(result, { seeded: true, typed: "x" });
    act(() => result.current.cancel());
    expect(result.current.allNodes[0].data.pluginConfig).toEqual({ seeded: true });
    expect(useWorkflowBuilderStore.getState().isDirty).toBe(true);
  });

  it("does not absorb a title edit made before the seed", () => {
    const { result } = setup("n1");
    act(() =>
      result.current.setAllNodes((c) => c.map((n) => ({ ...n, data: { ...n.data, title: "Edited" } }))),
    );
    act(() => {
      result.current.markSeeded();
      result.current.setAllNodes((c) =>
        c.map((n) => ({ ...n, data: { ...n.data, pluginConfig: { seeded: true } } })),
      );
    });
    act(() => result.current.cancel());
    expect(result.current.allNodes[0].data.title).toBe("Route");
    expect(result.current.allNodes[0].data.pluginConfig).toEqual({ seeded: true });
  });

  it("takes a fresh snapshot after the modal was closed and reopened", () => {
    const { result, rerender } = setup("n1");
    edit(result, { a: 2 });
    rerender({ id: null });
    rerender({ id: "n1" });
    edit(result, { a: 3 });
    act(() => result.current.cancel());
    expect(result.current.allNodes[0].data.pluginConfig).toEqual({ a: 2 });
  });
});
