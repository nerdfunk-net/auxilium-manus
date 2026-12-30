import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConfigMapPage } from "./config-map-page";
import { useConfigMapStore } from "./stores/config-map-store";

const state = vi.hoisted(() => ({
  sources: [] as { source_id: string }[],
  repositories: [] as { name: string; kinds: string[] }[],
  mapError: null as Error | null,
  requests: [] as unknown[],
}));

vi.mock("@/hooks/queries/use-nautobot-configured-sources-query", () => ({
  useNautobotConfiguredSourcesQuery: () => ({ data: state.sources, error: null }),
}));
vi.mock("@/hooks/queries/use-config-map-queries", () => ({
  useConfigRepositoriesQuery: () => ({ data: state.repositories, error: null }),
  useConfigMapQuery: (request: unknown) => {
    state.requests.push(request);
    return { data: undefined, error: state.mapError, isFetching: false };
  },
}));
vi.mock("@/hooks/queries/use-netmiko-device-search-query", () => ({
  useNetmikoDeviceSearchQuery: () => ({
    data: { devices: [{ id: "d1", name: "lab-1" }] },
    isError: false,
  }),
}));

describe("ConfigMapPage", () => {
  beforeEach(() => {
    useConfigMapStore.getState().reset();
    state.sources = [{ source_id: "main" }];
    state.repositories = [{ name: "configs", kinds: ["startup"] }];
    state.mapError = null;
    state.requests = [];
  });

  it("reads the map of the picked device from the only repository", () => {
    render(<ConfigMapPage />);
    const input = screen.getByLabelText("Device");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "lab" } });
    fireEvent.click(screen.getByRole("button", { name: "lab-1" }));

    expect(state.requests.at(-1)).toEqual({
      sourceId: "main",
      deviceName: "lab-1",
      kind: "startup",
      repository: "configs",
    });
  });

  it("keeps the picked device when the user comes back to the page", () => {
    useConfigMapStore.getState().setDevice({ id: "d1", name: "lab-1" });

    const first = render(<ConfigMapPage />);
    first.unmount();
    render(<ConfigMapPage />);

    expect((screen.getByLabelText("Device") as HTMLInputElement).value).toBe("lab-1");
    expect(state.requests.at(-1)).toMatchObject({ deviceName: "lab-1" });
  });

  it("says when no repository is set up and shows server errors", () => {
    state.repositories = [];
    state.mapError = new Error("No backup file exists for this device");

    render(<ConfigMapPage />);

    expect(screen.getByText(/No git repository has a config backup path/)).toBeDefined();
    expect(screen.getByRole("alert").textContent).toContain("No backup file exists");
  });
});
