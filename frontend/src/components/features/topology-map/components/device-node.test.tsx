// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { type NodeProps, ReactFlowProvider } from "@xyflow/react";
import { describe, expect, it, vi } from "vitest";

import { DeviceNode, type DeviceNodeType } from "./device-node";

function renderNode(data: Partial<DeviceNodeType["data"]> = {}) {
  const onNodeClick = vi.fn();
  const props = {
    data: {
      name: "sw2",
      added: false,
      marked: false,
      color: "default",
      add: null,
      ...data,
    },
  } as unknown as NodeProps<DeviceNodeType>;
  render(
    <ReactFlowProvider>
      {/* Stands for React Flow's node wrapper, which selects on click. */}
      {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
      <div onClick={onNodeClick}>
        <DeviceNode {...props} />
      </div>
    </ReactFlowProvider>,
  );
  return { onNodeClick };
}

const button = () =>
  screen.queryByRole("button", { name: "Add sw2" }) as HTMLButtonElement | null;

describe("DeviceNode", () => {
  it("has no (+) when there is nothing to add", () => {
    renderNode();
    expect(button()).toBeNull();
  });

  it("adds on click without the click reaching the node", () => {
    const run = vi.fn();
    const { onNodeClick } = renderNode({ add: { run, blocked: null } });

    fireEvent.click(button()!);

    expect(run).toHaveBeenCalledTimes(1);
    expect(onNodeClick).not.toHaveBeenCalled();
    // Neither drags the box nor pans the map.
    expect(button()!.className).toContain("nodrag");
    expect(button()!.className).toContain("nopan");
  });

  it("is greyed, says why and does nothing while adding is not possible", () => {
    const run = vi.fn();
    const blocked = "Choose an SSH login to read devices live.";
    const { onNodeClick } = renderNode({ add: { run, blocked } });

    fireEvent.click(button()!);

    expect(run).not.toHaveBeenCalled();
    expect(onNodeClick).not.toHaveBeenCalled();
    expect(button()!.getAttribute("aria-disabled")).toBe("true");
    expect(button()!.title).toBe(blocked);
  });
});
