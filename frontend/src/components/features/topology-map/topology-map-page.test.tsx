import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/lib/auth-store";

import { useTopologyMapStore } from "./stores/topology-map-store";
import { TopologyMapPage } from "./topology-map-page";
import { type Diagram, MAX_MANUAL_LINKS } from "./types/topology-map";

const state = vi.hoisted(() => ({
  apiCall: vi.fn(),
  permissions: true,
  sources: ["main"],
}));

vi.mock("@/hooks/use-api", () => ({
  useApi: () => ({ apiCall: state.apiCall }),
}));
vi.mock("@/lib/permissions", () => ({
  hasPermission: () => state.permissions,
  hasRole: () => false,
}));
// React Flow needs a real layout engine; the canvas is checked in the browser and by its utils.
vi.mock("./components/map-canvas", async () => {
  const { useTopologyMapStore: store } =
    await import("./stores/topology-map-store");
  return {
    MapCanvas: ({
      diagram,
      onAdd,
      blocked,
      onDropItem,
    }: {
      diagram: Diagram;
      onAdd: (name: string) => void;
      blocked: string | null;
      onDropItem: (position: { x: number; y: number }) => void;
    }) => (
      <div>
        <button type="button" onClick={() => onDropItem({ x: 400, y: 200 })}>
          canvas-drop-item
        </button>
        <button type="button" onClick={() => onAdd("sw2")}>
          canvas-add-sw2
        </button>
        <span>canvas-blocked: {blocked ?? "no"}</span>
        {diagram.nodes.map((node) => (
          <button
            key={node.id}
            type="button"
            onClick={(event) =>
              store.getState().selectNode(node.name, event.shiftKey)
            }
          >
            node-{node.name}
          </button>
        ))}
        {diagram.links.map((link, index) => (
          <button
            key={index}
            type="button"
            onClick={(event) =>
              store.getState().selectLink(diagram.links, index, event.shiftKey)
            }
          >
            link-{index}
          </button>
        ))}
      </div>
    ),
  };
});
vi.mock("@/hooks/queries/use-nautobot-configured-sources-query", () => ({
  useNautobotConfiguredSourcesQuery: () => ({
    data: state.sources.map((source_id) => ({ source_id })),
    error: null,
  }),
}));
vi.mock("@/hooks/queries/use-netmiko-device-search-query", () => ({
  useNetmikoDeviceSearchQuery: () => ({
    data: { devices: [{ id: "d1", name: "r1" }] },
    isError: false,
  }),
}));
vi.mock(
  "@/components/features/settings/credentials/hooks/use-credentials-query",
  () => ({
    useCredentialsQuery: () => ({ data: { credentials: [] } }),
  }),
);

const DIAGRAM = {
  nodes: [
    { id: "n1", name: "r1", added: true, in_inventory: true },
    { id: "n2", name: "sw2", added: false, in_inventory: true },
  ],
  links: [
    {
      a_id: "n1",
      a: "r1",
      a_port: "Gi0/1",
      a_label: "Gi0/1",
      b_id: "n2",
      b: "sw2",
      b_port: "Gi0/2",
      b_label: "Gi0/2",
      via: ["cable"],
    },
  ],
  omitted_nodes: 0,
  omitted_links: 0,
};

const withNeighbour = (extra: Record<string, unknown>) => ({
  ...DIAGRAM,
  nodes: DIAGRAM.nodes.map((node) =>
    node.added ? node : { ...node, ...extra },
  ),
});

function answer(endpoint: string) {
  if (endpoint === "topology-map/diagram") return Promise.resolve(DIAGRAM);
  if (endpoint === "topology-map/device-functions") {
    return Promise.resolve({ custom_functions: [], rules: [] });
  }
  if (endpoint === "topology-map/device-functions/resolve") {
    return Promise.resolve({
      functions: { r1: { function: "Core", rule: 1 } },
    });
  }
  return Promise.resolve({ name: "r1", ip: "10.0.0.1", links: [], notes: [] });
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <TopologyMapPage />
    </QueryClientProvider>,
  );
}

function pickDevice() {
  const input = screen.getByLabelText("Device");
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: "r1x" } });
  fireEvent.click(screen.getByRole("button", { name: "r1" }));
}

describe("TopologyMapPage", () => {
  beforeEach(() => {
    window.localStorage.clear();
    useTopologyMapStore.getState().reset();
    state.apiCall.mockReset().mockImplementation(answer);
    state.permissions = true;
    state.sources = ["main"];
  });

  it("reads a picked device from Nautobot and draws the map", async () => {
    renderPage();
    pickDevice();

    await screen.findByText("node-r1");
    expect(state.apiCall).toHaveBeenCalledWith(
      "topology-map/neighbors/nautobot",
      {
        method: "POST",
        body: JSON.stringify({ source_id: "main", device_name: "r1" }),
      },
    );
    expect(screen.getByRole("button", { name: "Remove r1" })).toBeTruthy();
  });

  it("shows the clicked device and offers to add it", async () => {
    renderPage();
    pickDevice();

    fireEvent.click(await screen.findByText("node-sw2"));

    expect(screen.getByRole("heading", { name: "Links of sw2" })).toBeTruthy();
    expect(
      screen.getByRole("button", { name: "Add this device" }),
    ).toHaveProperty("disabled", false);
    expect(screen.getByText("(cable)")).toBeTruthy();
  });

  it("shows a link and goes back to the device list", async () => {
    renderPage();
    pickDevice();

    fireEvent.click(await screen.findByText("link-0"));

    expect(screen.getByRole("heading", { name: "Link" })).toBeTruthy();
    expect(screen.getByText("r1 Gi0/1 - sw2 Gi0/2")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "View" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.getByRole("heading", { name: "View" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Devices" })).toBeTruthy();
  });

  it("counts several selected things", async () => {
    renderPage();
    pickDevice();

    fireEvent.click(await screen.findByText("node-sw2"));
    fireEvent.click(screen.getByText("link-0"), { shiftKey: true });

    expect(
      screen.getByRole("heading", { name: "1 device, 1 link" }),
    ).toBeTruthy();
  });

  it("selects all links of the shown device", async () => {
    renderPage();
    pickDevice();
    fireEvent.click(await screen.findByText("node-sw2"));

    fireEvent.click(
      screen.getByRole("button", { name: "Select all its links" }),
    );

    expect(screen.getByRole("heading", { name: "Link" })).toBeTruthy();
  });

  it("colors and dashes the selected link, and resets it", async () => {
    renderPage();
    pickDevice();
    fireEvent.click(await screen.findByText("link-0"));

    fireEvent.click(screen.getByRole("button", { name: "Red" }));
    fireEvent.click(screen.getByRole("button", { name: "Dashed" }));
    expect(useTopologyMapStore.getState().linkStyles[0]!.style).toEqual({
      color: "red",
      line: "dashed",
    });
    expect(
      screen.getByRole("button", { name: "Red" }).getAttribute("aria-pressed"),
    ).toBe("true");

    fireEvent.click(screen.getByRole("button", { name: "Reset to default" }));
    expect(useTopologyMapStore.getState().linkStyles).toEqual([]);
    expect(
      screen
        .getByRole("button", { name: "Solid" })
        .getAttribute("aria-pressed"),
    ).toBe("true");
  });

  it("colors the selected device, and links and devices together", async () => {
    renderPage();
    pickDevice();
    fireEvent.click(await screen.findByText("node-sw2"));

    fireEvent.click(screen.getByRole("button", { name: "Green" }));
    expect(useTopologyMapStore.getState().nodeStyles).toEqual({
      sw2: { color: "green" },
    });

    fireEvent.click(screen.getByText("link-0"), { shiftKey: true });
    expect(screen.queryByRole("button", { name: "Dashed" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Blue" }));
    expect(useTopologyMapStore.getState().nodeStyles).toEqual({
      sw2: { color: "blue" },
    });
    expect(useTopologyMapStore.getState().linkStyles[0]!.style).toEqual({
      color: "blue",
    });
  });

  it("asks for a login before it reads a device live", () => {
    useTopologyMapStore.getState().setNextOrigin("live");
    renderPage();
    pickDevice();

    expect(
      screen.getByText("Choose an SSH login to read devices live."),
    ).toBeTruthy();
    expect(state.apiCall).not.toHaveBeenCalled();
  });

  it("removes a device and its manual links", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");
    useTopologyMapStore
      .getState()
      .addManualLink({ a: "r1", aPort: "", b: "sw2", bPort: "" });

    fireEvent.click(screen.getByRole("button", { name: "Remove r1" }));

    expect(useTopologyMapStore.getState().devices).toEqual([]);
    expect(useTopologyMapStore.getState().manualLinks).toEqual([]);
  });

  it("shows why a device could not be read", async () => {
    state.apiCall.mockImplementation((endpoint: string) =>
      endpoint === "topology-map/diagram"
        ? Promise.resolve(DIAGRAM)
        : Promise.reject(
            new Error("No device with exactly that name is in the inventory"),
          ),
    );
    renderPage();
    pickDevice();

    expect(
      await screen.findByText(/No device with exactly that name/),
    ).toBeTruthy();
  });

  it("forgets the map when the session ends", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");

    useAuthStore.getState().expireSession();

    expect(useTopologyMapStore.getState().devices).toEqual([]);
  });

  it("folds the panel away and back", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");

    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));
    expect(screen.queryByRole("button", { name: "Remove r1" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Expand panel" }));
    expect(screen.getByRole("button", { name: "Remove r1" })).toBeTruthy();
  });

  it("resizes the panel with the keyboard, within limits", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");
    const handle = screen.getByRole("separator", { name: "Resize panel" });

    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(handle.getAttribute("aria-valuenow")).toBe("408");

    for (let i = 0; i < 20; i += 1)
      fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(handle.getAttribute("aria-valuenow")).toBe("300");

    fireEvent.doubleClick(handle);
    expect(handle.getAttribute("aria-valuenow")).toBe("384");
  });

  it("sets the labels of a link, with a direction for each end", async () => {
    renderPage();
    pickDevice();
    fireEvent.click(await screen.findByText("link-0"));
    const press = (group: string, name: string) =>
      fireEvent.click(
        within(screen.getByRole("group", { name: group })).getByRole("button", {
          name,
        }),
      );

    press("Label direction", "Along the line");
    expect(useTopologyMapStore.getState().linkStyles[0]!.style).toEqual({
      direction: "along",
    });

    press("Labels", "Two");
    expect(screen.queryByRole("group", { name: "Label direction" })).toBeNull();
    press("Label at sw2", "Along the line");
    expect(useTopologyMapStore.getState().linkStyles[0]!.style).toMatchObject({
      labels: "two",
      endDirections: { sw2: "along" },
    });

    press("Labels", "None");
    expect(screen.queryByRole("group", { name: "Label at sw2" })).toBeNull();
  });

  it("selects all links, to style them together", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    for (const group of ["Link line", "Link color", "Link labels"]) {
      expect(screen.queryByRole("group", { name: group })).toBeNull();
    }
    expect(screen.queryByRole("combobox", { name: "Lines" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Select all links" }));
    fireEvent.click(screen.getByRole("button", { name: "Red" }));

    expect(useTopologyMapStore.getState().linkStyles[0]!.style).toEqual({
      color: "red",
    });
  });

  it("shows the line shape of the selected link", async () => {
    renderPage();
    pickDevice();
    fireEvent.click(await screen.findByText("link-0"));
    const shape = () =>
      screen.getByRole("combobox", { name: "Line shape" }).textContent;
    expect(shape()).toContain("Smoothstep");

    useTopologyMapStore
      .getState()
      .setLinkStyle(DIAGRAM.links as Diagram["links"], [0], {
        shape: "step",
      });

    await waitFor(() => expect(shape()).toContain("Step"));
    fireEvent.click(screen.getByRole("button", { name: "Reset to default" }));
    expect(shape()).toContain("Smoothstep");
  });

  it("lets the canvas add a neighbour with the current source", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("canvas-blocked: no");

    fireEvent.click(screen.getByText("canvas-add-sw2"));

    await waitFor(() =>
      expect(state.apiCall).toHaveBeenCalledWith(
        "topology-map/neighbors/nautobot",
        {
          method: "POST",
          body: JSON.stringify({ source_id: "main", device_name: "sw2" }),
        },
      ),
    );
    expect(useTopologyMapStore.getState().selection.nodes).toEqual(["sw2"]);
  });

  it("tells the canvas why no device can be added", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("canvas-blocked: no");

    useTopologyMapStore.getState().setNextOrigin("live");

    expect(
      await screen.findByText(
        "canvas-blocked: Choose an SSH login to read devices live.",
      ),
    ).toBeTruthy();
  });

  it("adds a neighbour by its inventory name, not the longer drawn one", async () => {
    state.apiCall.mockImplementation((endpoint: string) =>
      endpoint === "topology-map/diagram"
        ? Promise.resolve(withNeighbour({ inventory_name: "sw2-inventory" }))
        : answer(endpoint),
    );
    renderPage();
    pickDevice();
    fireEvent.click(await screen.findByText("node-sw2"));

    useTopologyMapStore.getState().setDeviceFunction(["sw2"], "Spine");
    fireEvent.click(screen.getByRole("button", { name: "Add this device" }));

    expect(useTopologyMapStore.getState().deviceFunctions).toEqual({
      "sw2-inventory": "Spine",
    });
    await waitFor(() =>
      expect(
        useTopologyMapStore.getState().devices.map((d) => d.name),
      ).toContain("sw2-inventory"),
    );
  });

  it("says why a neighbour cannot be added when the lookup was unclear", async () => {
    state.apiCall.mockImplementation((endpoint: string) =>
      endpoint === "topology-map/diagram"
        ? Promise.resolve(
            withNeighbour({
              in_inventory: false,
              inventory_note: "not looked up (limit)",
            }),
          )
        : answer(endpoint),
    );
    renderPage();
    pickDevice();

    fireEvent.click(await screen.findByText("node-sw2"));

    expect(screen.getByText(/not looked up \(limit\)/)).toBeTruthy();
    expect(screen.queryByText(/is not in Nautobot/)).toBeNull();
  });

  it("stops at as many manual links as the server takes", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");
    const { addManualLink } = useTopologyMapStore.getState();

    for (let i = 0; i <= MAX_MANUAL_LINKS; i += 1) {
      addManualLink({ a: "r1", aPort: `p${i}`, b: "sw2", bPort: "" });
    }

    expect(useTopologyMapStore.getState().manualLinks).toHaveLength(
      MAX_MANUAL_LINKS,
    );
    expect(await screen.findByText(/at most 200 manual links/)).toBeTruthy();
  });

  it("keeps the last drawing when the next one is refused", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-sw2");
    state.apiCall.mockRejectedValue(new Error("The map has too many links"));

    useTopologyMapStore
      .getState()
      .addManualLink({ a: "r1", aPort: "", b: "sw2", bPort: "" });

    expect(await screen.findByText("The map has too many links")).toBeTruthy();
    expect(screen.getByText("node-sw2")).toBeTruthy();
  });

  it("switches the grid and snapping in the status bar, both off at first", async () => {
    renderPage();
    const button = (name: string) => screen.getByRole("button", { name });
    expect(button("Show grid").getAttribute("aria-pressed")).toBe("false");
    expect(button("Snap to grid").getAttribute("aria-pressed")).toBe("false");

    fireEvent.click(button("Show grid"));
    fireEvent.click(button("Snap to grid"));

    expect(useTopologyMapStore.getState()).toMatchObject({
      showGrid: true,
      snapToGrid: true,
    });
    pickDevice();
    await screen.findByText("node-r1");
    expect(screen.getByRole("contentinfo").textContent).toContain(
      "2 devices, 1 link",
    );
  });

  it("says which function the rules give the selected device", async () => {
    renderPage();
    pickDevice();

    fireEvent.click(await screen.findByText("node-r1"));

    const choice = await screen.findByRole("combobox", { name: "Function" });
    await waitFor(() =>
      expect(choice.textContent).toBe("Automatic: Core (rule 1)"),
    );
  });

  it("lets the user set a device's function and give it back", async () => {
    renderPage();
    pickDevice();
    fireEvent.click(await screen.findByText("node-r1"));
    const choose = (name: RegExp) => {
      fireEvent.keyDown(screen.getByRole("combobox", { name: "Function" }), {
        key: "Enter",
      });
      fireEvent.click(screen.getByRole("option", { name }));
    };

    choose(/^Spine$/);
    expect(useTopologyMapStore.getState().deviceFunctions).toEqual({
      r1: "Spine",
    });
    choose(/^Automatic/);
    expect(useTopologyMapStore.getState().deviceFunctions).toEqual({});
  });

  it("adds a label and edits it in the right panel", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));

    fireEvent.click(screen.getByRole("button", { name: "Add new Item" }));
    fireEvent.doubleClick(screen.getByRole("button", { name: "Label" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Text" }), {
      target: { value: "Building A" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Large" }));

    expect(useTopologyMapStore.getState().annotations).toMatchObject([
      { kind: "label", text: "Building A", size: "large" },
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(useTopologyMapStore.getState().annotations).toEqual([]);
  });

  it("places a dropped item where it was dropped, on an empty map", () => {
    renderPage();

    fireEvent.click(screen.getByText("canvas-drop-item"));
    fireEvent.click(screen.getByRole("button", { name: "Frame" }));
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    // The middle of a frame of 320 x 200.
    expect(useTopologyMapStore.getState().annotations).toMatchObject([
      { kind: "box", x: 240, y: 100 },
    ]);
    expect(useTopologyMapStore.getState().sourceId).toBe("main");
    expect(screen.queryByText("Item library")).toBeNull();
  });

  it("keeps Add new Item at hand when the panel is folded", () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Collapse panel" }));

    fireEvent.click(screen.getByRole("button", { name: "Add new Item" }));

    expect(screen.getByText("Item library")).toBeTruthy();
    expect(screen.queryByLabelText("Device")).toBeNull();
  });

  it("aligns several selected items from the right panel", () => {
    renderPage();
    const store = useTopologyMapStore;
    act(() => {
      store.getState().addAnnotation("box", { x: 200, y: 100 });
      store.getState().addAnnotation("box", { x: 600, y: 400 });
    });
    expect(screen.queryByTitle("Align left")).toBeNull();
    const ids = store.getState().annotations.map((a) => a.id);
    act(() => store.getState().selectAnnotations(ids));

    fireEvent.click(screen.getByTitle("Align left"));

    expect(store.getState().annotations.map((a) => a.x)).toEqual([40, 40]);
  });

  it("aligns devices and labels selected together", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");
    const store = useTopologyMapStore;
    act(() => store.getState().addAnnotation("label", { x: 900, y: 500 }));
    const [label] = store.getState().annotations;
    act(() => store.getState().selectNode("r1", true));

    expect(screen.getByText("1 device, 1 annotation")).toBeTruthy();
    await waitFor(() => {
      fireEvent.click(screen.getByTitle("Align left"));
      expect(store.getState().positions).not.toBeNull();
    });

    const [moved] = store.getState().annotations;
    const [device] = Object.values(store.getState().positions!);
    expect(moved!.x).toBe(device!.x);
    expect(moved!.y).toBe(label!.y);
  });

  it("keeps items placed before the sources arrived when a device comes", async () => {
    state.sources = [];
    const view = renderPage();
    fireEvent.click(screen.getByText("canvas-drop-item"));
    fireEvent.doubleClick(screen.getByRole("button", { name: "Label" }));
    state.sources = ["main"];
    // The stubbed query answers on the next render.
    act(() => useTopologyMapStore.getState().setNextOrigin("live"));
    act(() => useTopologyMapStore.getState().setNextOrigin("nautobot"));

    await waitFor(() =>
      expect(useTopologyMapStore.getState().sourceId).toBe("main"),
    );
    pickDevice();
    await screen.findByText("node-r1");

    expect(useTopologyMapStore.getState().annotations).toHaveLength(1);
    view.unmount();
  });

  it("waits with the canvas until the first drawing is there", async () => {
    state.apiCall.mockImplementation((endpoint: string) =>
      endpoint === "topology-map/diagram"
        ? new Promise(() => {})
        : answer(endpoint),
    );
    renderPage();
    expect(screen.getByText("canvas-drop-item")).toBeTruthy();

    pickDevice();

    expect(await screen.findByText("Drawing the map…")).toBeTruthy();
    expect(screen.queryByText("canvas-drop-item")).toBeNull();
  });

  it("keeps the canvas when the first drawing is refused", async () => {
    state.apiCall.mockImplementation((endpoint: string) =>
      endpoint === "topology-map/diagram"
        ? Promise.reject(new Error("refused"))
        : answer(endpoint),
    );
    renderPage();
    pickDevice();

    await screen.findByText("refused");

    expect(screen.getByText("canvas-drop-item")).toBeTruthy();
  });

  it("saves a map of items only under the configured source", () => {
    renderPage();
    fireEvent.click(screen.getByText("canvas-drop-item"));
    fireEvent.doubleClick(screen.getByRole("button", { name: "Label" }));

    fireEvent.keyDown(window, { key: "s", ctrlKey: true });

    expect(screen.getByRole("heading", { name: "Save Map As" })).toBeTruthy();
    expect(useTopologyMapStore.getState().sourceId).toBe("main");
  });

  it("offers the SVG, not auto layout, for a map of items only", () => {
    renderPage();

    act(() => useTopologyMapStore.getState().addAnnotation("box"));

    const bar = within(screen.getByRole("contentinfo"));
    expect(bar.getByRole("button", { name: "SVG" })).toBeTruthy();
    expect(bar.queryByRole("button", { name: "Auto layout" })).toBeNull();
  });

  it("does not call the direction of a slanted line mixed", () => {
    renderPage();
    act(() => useTopologyMapStore.getState().addAnnotation("line"));
    const [line] = useTopologyMapStore.getState().annotations;

    act(() =>
      useTopologyMapStore
        .getState()
        .updateAnnotations([line!.id], { width: 200, height: 200 }),
    );

    expect(screen.getByText("Direction")).toBeTruthy();
    expect(screen.queryByText("Direction (mixed)")).toBeNull();
  });

  it("offers auto layout and the SVG download in the status bar", async () => {
    renderPage();
    const bar = within(screen.getByRole("contentinfo"));
    expect(bar.queryByRole("button", { name: "SVG" })).toBeNull();

    pickDevice();

    const svg = await bar.findByRole<HTMLButtonElement>("button", {
      name: "SVG",
    });
    await waitFor(() => expect(svg.disabled).toBe(false));
    fireEvent.click(bar.getByRole("button", { name: "Auto layout" }));
    expect(screen.getByRole("dialog", { name: "Auto layout" })).toBeTruthy();
  });

  const SUMMARY = {
    id: 3,
    name: "core",
    creator_id: null,
    creator_username: "admin",
    description: null,
    folder: "/",
    visibility: "public",
    created_at: "2026-12-31T10:00:00Z",
    updated_at: "2026-12-31T10:00:00Z",
  };
  const CONTENT = {
    source_id: "main",
    devices: [
      {
        name: "r1",
        origin: "nautobot",
        driver: "",
        ip: null,
        links: [],
        notes: [],
        error: null,
      },
    ],
    manual_links: [],
    view: { hide_neighbors: false, direction: "LR" },
    positions: null,
    link_styles: [],
    node_styles: {},
  };

  function answerMaps(mine: boolean) {
    const map = { ...SUMMARY, creator_id: mine ? 1 : 2 };
    useAuthStore.setState({
      user: {
        id: 1,
        username: "a",
        is_active: true,
        must_change_password: false,
        roles: [],
        permissions: [],
      },
    });
    state.apiCall.mockImplementation((endpoint: string) => {
      if (endpoint === "topology-map/maps")
        return Promise.resolve({ maps: [map] });
      if (endpoint.startsWith("topology-map/maps/check-name"))
        return Promise.resolve({ available: true });
      if (endpoint.startsWith("topology-map/maps"))
        return Promise.resolve({ ...map, content: CONTENT });
      return answer(endpoint);
    });
  }

  async function fileMenu(entry: RegExp) {
    fireEvent.keyDown(screen.getByRole("button", { name: "File" }), {
      key: "Enter",
    });
    fireEvent.click(await screen.findByRole("menuitem", { name: entry }));
  }

  async function openMap() {
    await fileMenu(/^Open/);
    fireEvent.click(await screen.findByRole("button", { name: /^core/ }));
    await screen.findByText("node-r1");
  }

  const mapName = () => screen.getByTestId("map-name").textContent;

  it("opens a saved map without reading devices again", async () => {
    answerMaps(true);
    renderPage();
    await openMap();

    expect(mapName()).toBe("core");
    const endpoints = state.apiCall.mock.calls.map((call) => String(call[0]));
    expect(endpoints.some((e) => e.includes("neighbors"))).toBe(false);
  });

  it("saves the open map with the time it was loaded", async () => {
    answerMaps(true);
    renderPage();
    await openMap();
    await fileMenu(/^SaveCtrl/);

    await waitFor(() =>
      expect(state.apiCall).toHaveBeenCalledWith(
        "topology-map/maps/3",
        expect.objectContaining({ method: "PUT" }),
      ),
    );
    const put = state.apiCall.mock.calls.find((c) => c[1]?.method === "PUT")!;
    expect(JSON.parse(put[1].body)).toEqual({
      content: {
        ...CONTENT,
        layout: null,
        annotations: [],
        device_functions: {},
      },
      expected_updated_at: SUMMARY.updated_at,
    });
  });

  it("saves someone else's map only as a new one", async () => {
    answerMaps(false);
    renderPage();
    await openMap();
    fireEvent.keyDown(window, { key: "s", ctrlKey: true });

    expect(screen.getByRole("heading", { name: "Save Map As" })).toBeTruthy();
  });

  it("asks before a new map drops unsaved changes", async () => {
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");
    expect(mapName()).toBe("Untitled map●");

    await fileMenu(/^New/);
    expect(screen.getByText("Discard unsaved changes?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));

    expect(screen.queryByText("node-r1")).toBeNull();
    expect(mapName()).toBe("Untitled map");
  });

  it("renames and deletes in Manage, not in Open", async () => {
    answerMaps(true);
    renderPage();
    await fileMenu(/^Open/);
    await screen.findByRole("button", { name: /^core/ });
    expect(screen.queryByRole("button", { name: "Delete core" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await fileMenu(/^Manage/);
    expect(
      await screen.findByRole("button", { name: "Delete core" }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^core/ }));
    expect(screen.getByRole("heading", { name: "Edit Map" })).toBeTruthy();
  });

  it("asks before another source drops unsaved changes", async () => {
    state.sources = ["main", "lab"];
    renderPage();
    pickDevice();
    await screen.findByText("node-r1");

    fireEvent.keyDown(screen.getByLabelText("Nautobot source"), {
      key: "Enter",
    });
    fireEvent.click(await screen.findByRole("option", { name: "lab" }));
    expect(screen.getByText("Discard unsaved changes?")).toBeTruthy();
    expect(useTopologyMapStore.getState().devices).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(useTopologyMapStore.getState().sourceId).toBe("lab");
    expect(useTopologyMapStore.getState().devices).toHaveLength(0);
  });
});
