import { beforeEach, describe, expect, it } from "vitest";

import type { TopologyMapDetail } from "../types/saved-map";
import { isDirty, useTopologyMapStore as store } from "./topology-map-store";

const DEVICE = {
  name: "r1",
  origin: "nautobot" as const,
  driver: "",
  status: "ready" as const,
  error: null,
  ip: null,
  links: [],
  notes: [],
};

const SAVED: TopologyMapDetail = {
  id: 7,
  name: "core",
  creator_id: 1,
  creator_username: "a",
  description: null,
  folder: "/",
  visibility: "private",
  created_at: "2026-12-31T10:00:00Z",
  updated_at: "2026-12-31T10:00:00Z",
  content: {
    source_id: "main",
    devices: [{ ...DEVICE }],
    manual_links: [],
    view: { hide_neighbors: false, direction: "TD" },
    positions: null,
    link_styles: [],
    node_styles: {},
  },
};

beforeEach(() => store.getState().reset());

describe("saved maps in the store", () => {
  it("has nothing to lose while empty", () => {
    expect(isDirty(store.getState())).toBe(false);
    store.getState().putDevice(DEVICE);
    expect(isDirty(store.getState())).toBe(true);
  });

  it("is clean after loading until something saved changes", () => {
    store.getState().loadMap(SAVED);
    expect(isDirty(store.getState())).toBe(false);
    expect(store.getState().view.direction).toBe("TD");
    expect(store.getState().savedMap?.id).toBe(7);

    store.getState().selectNode("r1", false);
    expect(isDirty(store.getState())).toBe(false);
    store.getState().setNodeStyle(["r1"], { color: "red" });
    expect(isDirty(store.getState())).toBe(true);
  });

  it("starts a new map on the same source", () => {
    store.getState().loadMap(SAVED);
    const before = store.getState().generation;
    store.getState().newMap();

    expect(store.getState().savedMap).toBeNull();
    expect(store.getState().devices).toEqual([]);
    expect(store.getState().sourceId).toBe("main");
    expect(store.getState().generation).toBeGreaterThan(before);
  });

  it("forgets the saved map when it is deleted, keeping the drawing", () => {
    store.getState().loadMap(SAVED);
    store.getState().detachMap(7);

    expect(store.getState().savedMap).toBeNull();
    expect(store.getState().devices).toHaveLength(1);
    expect(isDirty(store.getState())).toBe(true);
  });

  it("keeps an older version after a rename, so the next save is still refused", () => {
    store.getState().loadMap(SAVED);
    const renamed = {
      ...SAVED,
      name: "edge",
      updated_at: "2026-12-31T12:00:00Z",
    };

    store.getState().renameSaved(renamed, "2026-12-31T11:00:00Z");
    expect(store.getState().savedMap).toMatchObject({
      name: "edge",
      updatedAt: SAVED.updated_at,
    });

    store.getState().renameSaved(renamed, SAVED.updated_at);
    expect(store.getState().savedMap?.updatedAt).toBe(renamed.updated_at);
  });
});
