import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Diagram } from "../types/topology-map";
import { AutoLayoutDialog } from "./auto-layout-dialog";

const state = vi.hoisted(() => ({ apiCall: vi.fn(), canWrite: true }));

vi.mock("@/hooks/use-api", () => ({
  useApi: () => ({ apiCall: state.apiCall }),
}));
vi.mock("@/lib/permissions", () => ({
  hasPermission: () => state.canWrite,
}));

const STORED = {
  custom_functions: ["Lab"],
  rules: [
    { source: "tag", field: "", value: "core", function: "Core" },
    { source: "name", field: "", value: "^lab-", function: "Lab" },
  ],
};

const onClose = vi.fn();
/** What Nautobot offers, by field; a field that is not here has nothing to choose from. */
let offered: Record<string, { value: string; label: string }[]> = {};
const option = (value: string, label = value) => ({ value, label });

const DIAGRAM: Diagram = {
  nodes: [
    { id: "n1", name: "c1", added: true, in_inventory: true },
    { id: "n2", name: "d1", added: false, in_inventory: false },
  ],
  links: [],
  omitted_nodes: 0,
  omitted_links: 0,
};
const RESOLVED = {
  functions: {
    c1: { function: "Core", rule: 1 },
    d1: { function: "Distribution", rule: 2 },
  },
};

function renderDialog() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <AutoLayoutDialog diagram={DIAGRAM} onClose={onClose} />
    </QueryClientProvider>,
  );
}

const button = (name: string) =>
  screen.getByRole<HTMLButtonElement>("button", { name });
const value = (rule: number) =>
  screen.getByRole<HTMLInputElement>("textbox", { name: `Rule ${rule} value` });

async function openSettings() {
  renderDialog();
  fireEvent.click(button("Settings"));
  await screen.findByRole("textbox", { name: "Rule 1 value" });
}

const saved = () =>
  JSON.parse(
    state.apiCall.mock.calls.find((call) => call[1]?.method === "PUT")![1].body,
  );

beforeEach(() => {
  state.canWrite = true;
  offered = {};
  useTopologyMapStore.getState().setSourceId("main");
  onClose.mockReset();
  state.apiCall.mockReset();
  state.apiCall.mockImplementation(
    (path: string, options?: { body?: string }) => {
      if (path.startsWith("sources/nautobot/field-values/")) {
        const field = path.split("/")[3]!.split("?")[0]!;
        return Promise.resolve({ field, values: offered[field] ?? [] });
      }
      if (path.endsWith("/resolve")) return Promise.resolve(RESOLVED);
      return Promise.resolve(options?.body ? JSON.parse(options.body) : STORED);
    },
  );
});

describe("AutoLayoutDialog", () => {
  it("arranges by what the user set, not by the rules", async () => {
    useTopologyMapStore.getState().setDeviceFunction(["D1"], "Core");
    renderDialog();
    await screen.findByText("On this map: 2 Core.");

    fireEvent.click(button("Apply Three-tier"));

    const { positions } = useTopologyMapStore.getState();
    expect(positions!.c1!.y).toBe(positions!.d1!.y);
  });

  it("does not arrange by rules that are not saved", async () => {
    await openSettings();
    fireEvent.change(value(1), { target: { value: "edge" } });

    fireEvent.click(button("Campus"));

    expect(await screen.findByText(/have unsaved changes/)).toBeTruthy();
    expect(button("Apply Three-tier").disabled).toBe(true);
  });

  it("arranges by the hand-set functions when the rules cannot be applied", async () => {
    state.apiCall.mockRejectedValue(new Error("Nautobot is down"));
    renderDialog();
    await screen.findByText("Nautobot is down");
    expect(button("Apply Three-tier").disabled).toBe(true);

    useTopologyMapStore.getState().setDeviceFunction(["c1"], "Core");
    await waitFor(() =>
      expect(button("Apply Three-tier").disabled).toBe(false),
    );
    fireEvent.click(button("Apply Three-tier"));

    expect(useTopologyMapStore.getState().layout).toEqual({
      template: "three-tier",
    });
  });

  it("closes only the picker's list on Escape", async () => {
    offered = { tag: [option("core")] };
    renderDialog();
    fireEvent.click(button("Settings"));
    await waitFor(() => expect(button("Rule 1 value").disabled).toBe(false));
    fireEvent.click(button("Rule 1 value"));

    fireEvent.keyDown(screen.getByPlaceholderText("Search..."), {
      key: "Escape",
    });

    expect(screen.queryByPlaceholderText("Search...")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Auto layout" })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("arranges the map by a template and closes", async () => {
    useTopologyMapStore.getState().setSourceId("main");
    renderDialog();
    await screen.findByText("On this map: 1 Core, 1 Distribution.");
    expect(
      screen.queryByRole("button", { name: "Apply Spine-Leaf" }),
    ).toBeNull();

    fireEvent.click(button("Apply Three-tier"));

    const { positions, layout } = useTopologyMapStore.getState();
    expect(positions!.c1!.y).toBeLessThan(positions!.d1!.y);
    expect(layout!.template).toBe("three-tier");
    expect(onClose).toHaveBeenCalled();
    expect(state.apiCall).toHaveBeenCalledWith(
      "topology-map/device-functions/resolve",
      {
        method: "POST",
        body: JSON.stringify({
          source_id: "main",
          devices: [
            { name: "c1", inventory_name: "c1" },
            { name: "d1", inventory_name: null },
          ],
        }),
      },
    );
  });

  it("does not offer the layout around a core without a core", async () => {
    useTopologyMapStore.getState().setDeviceFunction(["c1"], "Access");
    renderDialog();

    await screen.findByText("No device has the function Core.");

    expect(button("Apply High availability campus").disabled).toBe(true);
    expect(button("Apply Three-tier").disabled).toBe(false);
  });

  it("lists the categories", () => {
    renderDialog();

    const nav = screen.getByRole("navigation", { name: "Layout categories" });
    expect(
      within(nav)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Campus", "Datacenter", "WAN", "Settings"]);
    fireEvent.click(button("WAN"));
    expect(screen.getByText("Campus with WAN edge")).toBeTruthy();
    expect(screen.queryByText("Three-tier")).toBeNull();
  });

  it("saves the rules in the order the user put them", async () => {
    await openSettings();
    expect(button("Save").disabled).toBe(true);

    fireEvent.click(button("Move Rule 2 up"));
    fireEvent.click(button("Save"));

    await waitFor(() =>
      expect(saved().rules).toEqual([STORED.rules[1], STORED.rules[0]]),
    );
    await waitFor(() => expect(button("Save").disabled).toBe(true));
  });

  it("does not save a rule without a value", async () => {
    await openSettings();

    fireEvent.click(button("Add rule"));
    expect(button("Save").disabled).toBe(true);

    fireEvent.change(value(3), { target: { value: " dist " } });
    fireEvent.click(button("Save"));

    await waitFor(() => expect(saved().rules[2].value).toBe("dist"));
  });

  it("keeps a function that a rule uses, and adds no name twice", async () => {
    await openSettings();
    expect(button("Remove function Lab").disabled).toBe(true);

    const name = screen.getByRole("textbox", { name: "New function" });
    fireEvent.change(name, { target: { value: "core" } });
    expect(button("Add function").disabled).toBe(true);
    fireEvent.change(name, { target: { value: "Firewall HA" } });
    fireEvent.click(button("Add function"));
    fireEvent.click(button("Delete Rule 2"));
    fireEvent.click(button("Remove function Lab"));
    fireEvent.click(button("Save"));

    await waitFor(() =>
      expect(saved().custom_functions).toEqual(["Firewall HA"]),
    );
  });

  it("asks before unsaved changes are lost", async () => {
    await openSettings();
    fireEvent.change(value(1), { target: { value: "edge" } });

    fireEvent.click(button("Close"));

    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(button("Discard"));
    expect(onClose).toHaveBeenCalled();
  });

  it("shows why the server refused the rules and keeps them", async () => {
    await openSettings();
    state.apiCall.mockRejectedValue(new Error("Not a regular expression: ("));
    fireEvent.change(value(2), { target: { value: "(" } });

    fireEvent.click(button("Save"));

    expect(await screen.findByText("Not a regular expression: (")).toBeTruthy();
    expect(value(2).value).toBe("(");
  });

  it("only shows the rules to someone who may not change them", async () => {
    state.canWrite = false;
    await openSettings();

    expect(screen.getByText(/needs the right to write settings/)).toBeTruthy();
    expect(value(1).closest("fieldset")!.disabled).toBe(true);
    expect(button("Add rule").disabled).toBe(true);
    expect(button("Save").disabled).toBe(true);
  });

  it("offers the tags, roles and custom fields of the map's source", async () => {
    offered = {
      tag: [option("core"), option("edge")],
      role: [option("Router")],
      custom_fields: [option("cf_net_role", "Network role")],
      cf_net_role: [option("dist")],
    };
    renderDialog();
    fireEvent.click(button("Settings"));

    await waitFor(() => expect(button("Rule 1 value").disabled).toBe(false));
    fireEvent.click(button("Rule 1 value"));
    // The list lies over the dialog, outside the row that it belongs to.
    const row = screen.getByRole("listitem", { name: "Rule 1", hidden: true });
    expect(row.contains(button("edge"))).toBe(false);
    fireEvent.click(button("edge"));

    const source = screen.getByRole("combobox", { name: "Rule 2 source" });
    fireEvent.keyDown(source, { key: "Enter" });
    fireEvent.click(screen.getByRole("option", { name: "Custom field" }));
    await waitFor(() => expect(button("Rule 2 field").disabled).toBe(false));
    fireEvent.click(button("Rule 2 field"));
    fireEvent.click(button("Network role"));
    await waitFor(() => expect(button("Rule 2 value").disabled).toBe(false));
    fireEvent.click(button("Rule 2 value"));
    fireEvent.click(button("dist"));
    fireEvent.click(button("Save"));

    await waitFor(() =>
      expect(saved().rules).toEqual([
        { source: "tag", field: "", value: "edge", function: "Core" },
        {
          source: "custom_field",
          field: "net_role",
          value: "dist",
          function: "Lab",
        },
      ]),
    );
  });
});
