import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useConfigMapStore } from "../stores/config-map-store";
import type { ConfigMapData } from "../types/config-map";
import { ConfigMindMap } from "./config-mind-map";

const engine = vi.hoisted(() => ({
  update: vi.fn(),
  folded: vi.fn(() => ["n.0.1"]),
  destroy: vi.fn(),
}));

vi.mock("../utils/markmap-engine", () => ({ createMap: () => engine }));

const DATA: ConfigMapData = { title: "LAB", repository: "r", committed_at: null, groups: [] };

describe("ConfigMindMap", () => {
  beforeEach(() => {
    useConfigMapStore.getState().reset();
    engine.update.mockClear();
  });

  it("restores the search and the folded branches of the same file", async () => {
    const first = render(<ConfigMindMap data={DATA} viewKey="a" />);
    await waitFor(() => expect(engine.update).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText("Search the config"), { target: { value: "bgp" } });
    first.unmount();
    engine.update.mockClear();

    render(<ConfigMindMap data={DATA} viewKey="a" />);

    await waitFor(() => expect(engine.update).toHaveBeenCalled());
    expect(engine.update.mock.calls[0][1]).toEqual(["n.0.1"]);
    expect((screen.getByLabelText("Search the config") as HTMLInputElement).value).toBe("bgp");
  });

  it("starts fresh for another file", async () => {
    useConfigMapStore.getState().setView({ key: "a", query: "bgp", folded: ["x"] });

    render(<ConfigMindMap data={DATA} viewKey="b" />);

    await waitFor(() => expect(engine.update).toHaveBeenCalled());
    expect(engine.update.mock.calls[0][1]).toEqual([]);
    expect((screen.getByLabelText("Search the config") as HTMLInputElement).value).toBe("");
  });
});
