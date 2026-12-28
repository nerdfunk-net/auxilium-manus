import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { BatfishDirectTargetFields } from "./batfish-direct-target-fields";

vi.mock("@/hooks/queries/use-batfish-networks-query", () => ({
  useBatfishNetworksQuery: () => ({ data: { networks: [] } }),
}));
vi.mock("@/hooks/queries/use-batfish-snapshots-query", () => ({
  useBatfishSnapshotsQuery: () => ({ data: { snapshots: [] } }),
}));
vi.mock("./batfish-source-select-dialog", () => ({
  BatfishSourceSelectDialog: () => null,
}));

const CLEAR_BUTTON = /Use this run's snapshot/;

function setup(config: Record<string, unknown>) {
  const onChange = vi.fn();
  render(<BatfishDirectTargetFields config={config} onChange={onChange} />);
  return onChange;
}

describe("BatfishDirectTargetFields", () => {
  it("offers no clear button and no warning when nothing is set", () => {
    setup({ output_key: "k" });
    expect(screen.queryByRole("button", { name: CLEAR_BUTTON })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("warns when a source is set without a network", () => {
    setup({ batfish_source_id: "batfish" });
    expect(screen.getByRole("alert").textContent).toContain("Set both Source and Network");
  });

  it("does not warn when source and network are both set", () => {
    setup({ batfish_source_id: "batfish", network: "manus-production" });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("clears source, network and snapshot and keeps the other keys", () => {
    const onChange = setup({
      output_key: "k",
      batfish_source_id: "batfish",
      network: "n",
      snapshot: "s",
    });
    fireEvent.click(screen.getByRole("button", { name: CLEAR_BUTTON }));
    expect(onChange).toHaveBeenCalledWith({
      output_key: "k",
      batfish_source_id: "",
      network: "",
      snapshot: "",
    });
  });
});

describe("BatfishDirectTargetFields with a run parameter", () => {
  function setupParam(config: Record<string, unknown>) {
    const onChange = vi.fn();
    render(<BatfishDirectTargetFields config={config} onChange={onChange} allowRunParam />);
    return onChange;
  }
  const PARAM = {
    batfish_source_id: "batfish",
    network_source: "run_param",
    network_param: "network_name",
  };

  it("offers no tabs unless the step allows a run parameter", () => {
    setup({});
    expect(screen.queryByRole("tab", { name: "Run parameter" })).toBeNull();
  });

  it("switching proposes the parameter name and clears the snapshot", () => {
    const onChange = setupParam({ batfish_source_id: "batfish", network: "n", snapshot: "s" });
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Run parameter" }), { button: 0 });
    expect(onChange).toHaveBeenCalledWith({
      batfish_source_id: "batfish",
      network: "n",
      snapshot: "",
      network_source: "run_param",
      network_param: "network_name",
    });
  });

  it("shows the parameter name and does not warn when source and name are set", () => {
    setupParam(PARAM);
    expect(screen.getByDisplayValue("network_name")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("warns when the parameter is named but no source is chosen", () => {
    setupParam({ ...PARAM, batfish_source_id: "" });
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("clearing also resets the run parameter keys", () => {
    const onChange = setupParam(PARAM);
    fireEvent.click(screen.getByRole("button", { name: CLEAR_BUTTON }));
    expect(onChange).toHaveBeenCalledWith({
      batfish_source_id: "",
      network: "",
      snapshot: "",
      network_source: "fixed",
      network_param: "",
    });
  });
});

describe("BatfishDirectTargetFields with a blank parameter name", () => {
  const BLANK = { network_source: "run_param", network_param: "" };

  function renderParam(config: Record<string, unknown>) {
    const onChange = vi.fn();
    render(<BatfishDirectTargetFields config={config} onChange={onChange} allowRunParam />);
    return onChange;
  }

  it("still warns and offers the way back when no source is set", () => {
    const onChange = renderParam(BLANK);
    expect(screen.getByRole("alert").textContent).toContain("parameter name");
    fireEvent.click(screen.getByRole("button", { name: CLEAR_BUTTON }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ network_source: "fixed" }));
  });

  it("warns about the parameter name when only the source is set", () => {
    renderParam({ ...BLANK, batfish_source_id: "batfish" });
    expect(screen.getByRole("alert").textContent).toContain("parameter name");
  });

  it("switches back to a fixed network", () => {
    const onChange = renderParam(BLANK);
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Fixed" }), { button: 0 });
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ network_source: "fixed", snapshot: "" }),
    );
  });
});
