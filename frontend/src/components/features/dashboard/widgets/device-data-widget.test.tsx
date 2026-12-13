import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DeviceDataWidget } from "@/components/features/dashboard/widgets/device-data-widget";

const dataQuery = vi.fn();

vi.mock("@/hooks/queries/use-dashboard-device-data-keys-query", () => ({
  useDashboardDeviceDataKeysQuery: () => ({
    data: { keys: [{ storage_key: "k", records: 3 }] },
    isLoading: false,
    error: null,
  }),
}));
vi.mock("@/hooks/queries/use-dashboard-device-data-paths-query", () => ({
  useDashboardDeviceDataPathsQuery: () => ({
    data: { paths: ["a.b"] },
    error: null,
  }),
}));
vi.mock("@/hooks/queries/use-dashboard-device-data-query", () => ({
  useDashboardDeviceDataQuery: (params: unknown, enabled: boolean) =>
    dataQuery(params, enabled),
}));

beforeEach(() => {
  dataQuery.mockReturnValue({ data: undefined, isLoading: false, error: null });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function openKeyList() {
  fireEvent.click(screen.getByLabelText("Storage key"));
}

describe("DeviceDataWidget first run", () => {
  it("keeps the form open after the first key is saved and does not query yet", () => {
    const onSettingsChange = vi.fn();
    const { rerender } = render(
      <DeviceDataWidget onSettingsChange={onSettingsChange} />,
    );

    openKeyList();
    fireEvent.click(screen.getByText("k (3)"));
    expect(onSettingsChange).toHaveBeenCalledWith({
      storageKey: "k",
      attributePath: "",
      matchValue: "",
      deviceName: "",
    });

    // The layout now carries the key, as it does right after the patch.
    rerender(
      <DeviceDataWidget
        onSettingsChange={onSettingsChange}
        settings={{ storageKey: "k" }}
      />,
    );
    expect(screen.getByText("What to show")).toBeTruthy();
    expect(dataQuery).toHaveBeenLastCalledWith(
      expect.objectContaining({ storageKey: "k" }),
      false,
    );
  });

  it("queries once the user closes the form", () => {
    render(
      <DeviceDataWidget settings={{ storageKey: "k", attributePath: "a.b" }} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Open settings" }));
    expect(dataQuery).toHaveBeenLastCalledWith(
      expect.objectContaining({ storageKey: "k" }),
      false,
    );
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText("What to show")).toBeNull();
    expect(dataQuery).toHaveBeenLastCalledWith(
      expect.objectContaining({ storageKey: "k", attributePath: "a.b" }),
      true,
    );
  });

  it("does not clear the path when the same key is picked again", () => {
    const onSettingsChange = vi.fn();
    render(
      <DeviceDataWidget
        onSettingsChange={onSettingsChange}
        settings={{ storageKey: "k", attributePath: "a.b" }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Open settings" }));
    openKeyList();
    fireEvent.click(screen.getAllByText("k (3)").at(-1) as HTMLElement);
    expect(onSettingsChange).not.toHaveBeenCalled();
  });

  it("saves a path that was typed but never blurred when the form closes", () => {
    const onSettingsChange = vi.fn();
    render(
      <DeviceDataWidget
        onSettingsChange={onSettingsChange}
        settings={{ storageKey: "k" }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Open settings" }));
    fireEvent.change(screen.getByLabelText(/Attribute path/), {
      target: { value: "a.b" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(onSettingsChange).toHaveBeenCalledWith({ attributePath: "a.b" });
  });
});

describe("DeviceDataWidget results", () => {
  const BASE = {
    mode: "value",
    storage_key: "k",
    attribute_path: "a.b",
    total_records: 3,
    matched: null,
    skipped: 0,
    groups: [],
    number: null,
    value: null,
    device_name: null,
    updated_at: null,
    truncated: false,
  };

  function showResult(result: object) {
    dataQuery.mockReturnValue({
      data: { ...BASE, ...result },
      isLoading: false,
      error: null,
    });
    render(
      <DeviceDataWidget
        settings={{ storageKey: "k", mode: "value", deviceName: "sw1" }}
      />,
    );
  }

  it("tells an unknown device from a missing attribute", () => {
    showResult({ device_name: null });
    expect(screen.getByText(/No device with this name/)).toBeTruthy();
    cleanup();
    showResult({ device_name: "sw1", value: null });
    expect(screen.getByText(/sw1 has no single value/)).toBeTruthy();
  });
});
