import { beforeEach, describe, expect, it } from "vitest";

import type { TopologyMapDetail } from "../types/saved-map";
import { isDirty, useTopologyMapStore as store } from "./topology-map-store";
import { newAnnotation } from "../utils/annotations";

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

describe("layout templates", () => {
  const layout = { template: "three-tier" as const };

  it("runs top to bottom, and is given up with the direction", () => {
    store.getState().applyLayout({ r1: { x: 1, y: 2 } }, layout, []);
    expect(store.getState().view.direction).toBe("TD");
    expect(store.getState().layout).toEqual(layout);

    store.getState().setView({ hideNeighbors: true });
    expect(store.getState().layout).toEqual(layout);
    store.getState().setView({ direction: "LR" });
    expect(store.getState().layout).toBeNull();
  });

  it("can be undone to the automatic arrangement", () => {
    store.getState().applyLayout({ r1: { x: 1, y: 2 } }, layout, []);

    store.getState().resetLayout();

    expect(store.getState().positions).toBeNull();
    expect(store.getState().layout).toBeNull();
  });
});

describe("annotations", () => {
  const layout = { template: "three-tier" as const };
  const mark = () => ({
    ...newAnnotation("label", { x: 0, y: 0 }, "template-label-0"),
    templated: true,
  });
  const kinds = () => store.getState().annotations.map((a) => a.id);

  it("adds one in the middle of the view and selects it", () => {
    store.getState().setViewCenter({ x: 500, y: 300 });

    store.getState().addAnnotation("box");

    const [box] = store.getState().annotations;
    expect(box).toMatchObject({ kind: "box", x: 340, y: 200 });
    expect(store.getState().selection.annotations).toEqual([box!.id]);
    store.getState().selectNode("r1", false);
    expect(store.getState().selection.annotations).toBeUndefined();
  });

  it("places one where it was dropped", () => {
    store.getState().setViewCenter({ x: 500, y: 300 });

    store.getState().addAnnotation("box", { x: 1000, y: 800 });

    expect(store.getState().annotations[0]).toMatchObject({ x: 840, y: 700 });
  });

  it("counts a map of annotations only as unsaved", () => {
    expect(isDirty(store.getState())).toBe(false);

    store.getState().addAnnotation("label");

    expect(isDirty(store.getState())).toBe(true);
  });

  it("takes a source for a map without one, keeping what is on it", () => {
    store.getState().addAnnotation("label");

    store.getState().adoptSourceId("main");
    store.getState().adoptSourceId("lab");

    expect(store.getState().sourceId).toBe("main");
    expect(store.getState().annotations).toHaveLength(1);
  });

  it("drops a template's marks with the last device", () => {
    store.getState().putDevice(DEVICE);
    store.getState().addAnnotation("label");
    const [mine] = kinds();
    store.getState().applyLayout({}, layout, [mark()]);

    store.getState().removeDevice("r1");

    expect(kinds()).toEqual([mine]);
  });

  it("keeps the user's own when a template comes and goes", () => {
    store.getState().addAnnotation("label");
    const [mine] = kinds();

    store.getState().applyLayout({}, layout, [mark()]);
    store.getState().applyLayout({}, layout, [mark()]);
    expect(kinds()).toEqual([mine, "template-label-0"]);

    store.getState().resetLayout();
    expect(kinds()).toEqual([mine]);
  });
});

describe("selecting devices with annotations", () => {
  const selection = () => store.getState().selection;

  beforeEach(() => store.getState().reset());

  it("adds one to the other, in either order", () => {
    const state = store.getState();
    state.selectNode("r1", false);
    state.selectAnnotation("t", true);
    state.selectNode("r2", true);

    expect(selection()).toMatchObject({
      nodes: ["r1", "r2"],
      annotations: ["t"],
    });
  });

  it("starts over on a plain click", () => {
    const state = store.getState();
    state.selectNodes(["r1"], ["t"]);
    state.selectAnnotation("u", false);

    expect(selection()).toMatchObject({ nodes: [], annotations: ["u"] });
  });
});

describe("adding links to a selection with annotations", () => {
  const LINKS = [{ a: "r1", a_port: "1", b: "r2", b_port: "1" }] as Parameters<
    ReturnType<typeof store.getState>["selectLink"]
  >[0];

  beforeEach(() => store.getState().reset());

  it("keeps them, in either order", () => {
    const state = store.getState();
    state.selectNodes(["r1"], ["t"]);
    state.selectLink(LINKS, 0, true);
    state.selectAnnotation("u", true);

    const { nodes, links, annotations } = store.getState().selection;
    expect(nodes).toEqual(["r1"]);
    expect(links).toHaveLength(1);
    expect(annotations).toEqual(["t", "u"]);
  });
});
