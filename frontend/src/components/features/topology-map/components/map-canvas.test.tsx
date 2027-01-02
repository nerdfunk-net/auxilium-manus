// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { useTopologyMapStore as store } from "../stores/topology-map-store";
import type { Diagram } from "../types/topology-map";
import { MapCanvas } from "./map-canvas";

const EMPTY = { nodes: [], links: [], omitted_nodes: 0, omitted_links: 0 };

beforeAll(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

function renderCanvas(diagram = EMPTY as Diagram) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MapCanvas
        diagram={diagram}
        onAdd={vi.fn()}
        blocked={null}
        onDropItem={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

const kinds = () => store.getState().annotations.map((a) => a.kind);

describe("MapCanvas delete keys", () => {
  beforeEach(() => store.getState().reset());

  it.each(["Delete", "Backspace"])(
    "removes the selected item on %s",
    async (key) => {
      act(() => {
        store.getState().addAnnotation("label");
        store.getState().addAnnotation("box"); // the selected one
      });
      renderCanvas();

      fireEvent.keyDown(document, { key, code: key });

      await waitFor(() => expect(kinds()).toEqual(["label"]));
      expect(store.getState().selection.annotations ?? []).toEqual([]);
    },
  );

  it("never removes a device", async () => {
    const node = { id: "n1", name: "r1", added: true, in_inventory: true };
    act(() => {
      store.getState().putDevice({
        name: "r1",
        origin: "nautobot",
        driver: "",
        status: "ready",
        error: null,
        ip: null,
        links: [],
        notes: [],
      });
      store.getState().setPositions({ r1: { x: 0, y: 0 } });
      store.getState().selectNode("r1", false);
    });
    const view = renderCanvas({ ...EMPTY, nodes: [node] });
    await waitFor(() => view.getByText("r1"));

    fireEvent.keyDown(document, { key: "Delete", code: "Delete" });
    await act(() => new Promise((done) => setTimeout(done, 20)));

    expect(view.getByText("r1")).toBeTruthy();
    expect(store.getState().devices).toHaveLength(1);
  });

  it("leaves it while a text field has the keys", async () => {
    act(() => store.getState().addAnnotation("line"));
    renderCanvas();
    const input = document.body.appendChild(document.createElement("input"));

    fireEvent.keyDown(input, { key: "Backspace", code: "Backspace" });
    await act(() => new Promise((done) => setTimeout(done, 20)));

    expect(kinds()).toEqual(["line"]);
    input.remove();
  });
});
