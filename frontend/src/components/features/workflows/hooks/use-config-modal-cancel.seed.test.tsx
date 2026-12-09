import { act, render } from "@testing-library/react";
import { useCallback, useEffect, useState } from "react";
import { beforeEach, describe, expect, it } from "vitest";

import { ConfigBaselineContext } from "@/components/features/workflow-steps/shared/config-baseline-context";
import { useSeedConfigOnce } from "@/components/features/workflow-steps/shared/use-seed-config";

import type { CanvasGroup, PersistedCanvasNode } from "../types/workflow-canvas";
import type { StaticAttributeDef } from "../types/workflow-persistence";
import { useConfigModalCancel } from "./use-config-modal-cancel";
import { useWorkflowBuilderStore } from "./use-workflow-builder-store";

const NODE = {
  id: "n1",
  type: "workflow",
  position: { x: 0, y: 0 },
  data: { kind: "route-on-attribute", title: "Route", pluginConfig: {} },
} as unknown as PersistedCanvasNode;

interface Probe {
  nodes: () => PersistedCanvasNode[];
  setNodes: (fn: (c: PersistedCanvasNode[]) => PersistedCanvasNode[]) => void;
  showPanel: (v: boolean) => void;
  cancel: () => void;
}

// Mirrors the real tree: the hook lives in the page, the seeding panel is a descendant that
// mounts later (Configuration tab) and writes the seed from its own effect.
function Panel({ onChange }: { onChange: (config: Record<string, unknown>) => void }) {
  const seed = useCallback(() => ({ seeded: true }), []);
  useSeedConfigOnce({ nodeId: "n1", config: {}, onChange, seed });
  return null;
}

function Harness({ onProbe }: { onProbe: (probe: Probe) => void }) {
  const [allNodes, setAllNodes] = useState([NODE]);
  const [groups, setGroups] = useState<CanvasGroup[]>([]);
  const [staticAttributes, setStaticAttributes] = useState<StaticAttributeDef[]>([]);
  const [panel, setPanel] = useState(false);
  const { cancel, markSeeded } = useConfigModalCancel("n1", {
    allNodes, groups, staticAttributes, setAllNodes, setGroups, setStaticAttributes,
  });
  const onChange = useCallback((config: Record<string, unknown>) => {
    setAllNodes((c) => c.map((n) => ({ ...n, data: { ...n.data, pluginConfig: config } })));
    useWorkflowBuilderStore.getState().markDirty();
  }, []);
  useEffect(() => {
    onProbe({ nodes: () => allNodes, setNodes: setAllNodes, showPanel: setPanel, cancel });
  }, [onProbe, allNodes, cancel]);
  return (
    <ConfigBaselineContext.Provider value={markSeeded}>
      {panel ? <Panel onChange={onChange} /> : null}
    </ConfigBaselineContext.Provider>
  );
}

describe("useConfigModalCancel with a real seeding panel", () => {
  beforeEach(() => useWorkflowBuilderStore.setState({ isDirty: false }));

  it("keeps the seed when the panel mounts on its own commit", () => {
    const probe = { current: null as Probe | null };
    render(<Harness onProbe={(p) => { probe.current = p; }} />);
    act(() => probe.current!.showPanel(true));
    act(() => probe.current!.cancel());
    expect(probe.current!.nodes()[0].data.pluginConfig).toEqual({ seeded: true });
    expect(useWorkflowBuilderStore.getState().isDirty).toBe(true);
  });

  it("keeps the seed when the panel mounts in the same commit as another canvas edit", () => {
    const probe = { current: null as Probe | null };
    render(<Harness onProbe={(p) => { probe.current = p; }} />);
    act(() => {
      probe.current!.setNodes((c) => c.map((n) => ({ ...n, data: { ...n.data, title: "Edited" } })));
      probe.current!.showPanel(true);
    });
    act(() => probe.current!.cancel());
    expect(probe.current!.nodes()[0].data.pluginConfig).toEqual({ seeded: true });
    expect(probe.current!.nodes()[0].data.title).toBe("Route");
  });
});
