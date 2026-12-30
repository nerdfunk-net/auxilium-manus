import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { isDryRun } from "./config";
import { UpdateNautobotCablePlugin } from "./index";

vi.mock("@/hooks/queries/use-nautobot-source-credentials", () => ({
  useNautobotSourceCredentials: () => ({ isReady: true, isLoading: false, url: "http://nb" }),
}));
vi.mock("../shared/nautobot-source-select-dialog", () => ({
  NautobotSourceSelectDialog: () => null,
}));
vi.mock("../shared/attribute-path-picker", () => ({
  AttributePathPicker: () => null,
}));

afterEach(cleanup);

function renderPanel(config: Record<string, unknown>) {
  const onChange = vi.fn();
  const { ConfigPanel } = UpdateNautobotCablePlugin;
  render(
    <ConfigPanel
      nodeId="n1"
      config={config}
      onChange={onChange}
      onPreview={() => undefined}
      workflowNodes={[]}
      workflowEdges={[]}
    />,
  );
  return onChange;
}

describe("UpdateNautobotCable ConfigPanel", () => {
  it("asks for the neighbor list", () => {
    renderPanel({});
    expect(screen.getByText("Choose the neighbor list to read.")).toBeTruthy();
  });

  it("patches the path immutably", () => {
    const config = { nautobot_source_id: "nb" };
    const onChange = renderPanel(config);
    fireEvent.change(screen.getByLabelText("neighbors_path"), {
      target: { value: "parsed.cdp" },
    });
    expect(onChange).toHaveBeenCalledWith({ ...config, neighbors_path: "parsed.cdp" });
    expect(config).toEqual({ nautobot_source_id: "nb" });
  });

  it("shows the delete scope only for sync", () => {
    renderPanel({ mode: "replace" });
    expect(screen.queryByRole("combobox", { name: "sync_scope" })).toBeNull();
    cleanup();
    renderPanel({ mode: "sync" });
    expect(screen.getByRole("combobox", { name: "sync_scope" })).toBeTruthy();
  });

  it("has dry run on until it is stored as off", () => {
    expect(isDryRun({})).toBe(true);
    for (const off of [false, 0, "false", "0", "no", " OFF ", ""]) {
      expect(isDryRun({ dry_run: off })).toBe(false);
    }
    for (const on of [true, 1, "true", "yes", null]) {
      expect(isDryRun({ dry_run: on })).toBe(true);
    }
    const onChange = renderPanel({});
    fireEvent.click(screen.getByRole("switch", { name: "dry_run" }));
    expect(onChange).toHaveBeenCalledWith({ dry_run: false });
  });
});
