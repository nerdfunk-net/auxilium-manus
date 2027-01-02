import { create } from "zustand";

import {
  type Annotation,
  type AnnotationKind,
  type AnnotationPatch,
  MAX_ANNOTATIONS,
} from "../types/annotations";
import type { AppliedLayout } from "../types/layout";
import type { TopologyMapDetail, TopologyMapSummary } from "../types/saved-map";
import type { LinkStyle, NodeStyle, SavedLinkStyle } from "../types/styles";
import {
  type DiagramLink,
  type ManualLink,
  MAX_MANUAL_LINKS,
  type MapDevice,
  type MapViewOptions,
  type Point,
  type Positions,
  type ReadOrigin,
  sameDevice,
  type Selection,
} from "../types/topology-map";
import { newAnnotation } from "../utils/annotations";
import {
  linkRefs,
  resetLinkStyles,
  selectedLinkIndexes,
  setLinkStyles,
} from "../utils/link-identity";
import { fromContent, snapshotOf } from "../utils/saved-map";

/** The saved map the drawing came from or went to. */
export interface SavedMapInfo {
  id: number;
  name: string;
  description: string;
  folder: string;
  visibility: TopologyMapSummary["visibility"];
  creatorId: number | null;
  updatedAt: string;
}

const infoOf = (map: TopologyMapSummary): SavedMapInfo => ({
  id: map.id,
  name: map.name,
  description: map.description ?? "",
  folder: map.folder ?? "/",
  visibility: map.visibility,
  creatorId: map.creator_id,
  updatedAt: map.updated_at,
});

interface TopologyMapState {
  savedMap: SavedMapInfo | null;
  /** The content as last loaded or saved, to tell whether there is something to lose. */
  savedSnapshot: string | null;
  /** Grows whenever another map takes the place of this one; late answers are dropped by it. */
  generation: number;
  loadMap: (map: TopologyMapDetail) => void;
  newMap: () => void;
  /** `snapshot` is what was sent, which the map may have moved on from since. */
  markSaved: (map: TopologyMapSummary, snapshot: string) => void;
  /**
   * Name, folder or visibility of the open map changed (Manage). `before` is the version that was
   * changed: if it was newer than the drawing's, the next save must still be refused.
   */
  renameSaved: (map: TopologyMapSummary, before: string) => void;
  detachMap: (id: number) => void;
  linkStyles: SavedLinkStyle[];
  /** `links` are all links of the map as drawn, `indexes` the ones to change. */
  setLinkStyle: (
    links: DiagramLink[],
    indexes: number[],
    patch: LinkStyle,
  ) => void;
  resetLinkStyle: (links: DiagramLink[], indexes: number[]) => void;
  /** By device name in lower case. */
  nodeStyles: Record<string, NodeStyle>;
  setNodeStyle: (names: string[], patch: NodeStyle) => void;
  resetNodeStyle: (names: string[]) => void;
  /** Functions set by hand, by device name in lower case; the others follow the rules. */
  deviceFunctions: Record<string, string>;
  /** `null` gives the devices back to the rules. */
  setDeviceFunction: (names: string[], name: string | null) => void;
  /** A drawn neighbour is added under its inventory name: what was set by hand goes along. */
  renameDeviceFunction: (from: string, to: string) => void;
  /** Dragging aids; like the overview, they are not part of a map. */
  showGrid: boolean;
  setShowGrid: (showGrid: boolean) => void;
  snapToGrid: boolean;
  setSnapToGrid: (snapToGrid: boolean) => void;
  overviewOpen: boolean;
  setOverviewOpen: (open: boolean) => void;
  panelCollapsed: boolean;
  setPanelCollapsed: (collapsed: boolean) => void;
  sourceId: string;
  /** Where the next added device is read from. */
  nextOrigin: ReadOrigin;
  credentialId: number | null;
  devices: MapDevice[];
  manualLinks: ManualLink[];
  view: MapViewOptions;
  selection: Selection;
  /** `additive` adds to the selection, or takes away what is already in it. */
  selectNode: (name: string, additive: boolean) => void;
  selectLink: (links: DiagramLink[], index: number, additive: boolean) => void;
  /** Replaces the selection by these devices and annotations. */
  selectNodes: (names: string[], annotations?: string[]) => void;
  selectLinksOf: (links: DiagramLink[], names: string[]) => void;
  selectAllLinks: (links: DiagramLink[]) => void;
  clearSelection: () => void;
  /** Where the user left the devices; `null` while the map arranges itself. */
  positions: Positions | null;
  setPositions: (positions: Positions | null) => void;
  /** The layout template the map was arranged with. */
  layout: AppliedLayout | null;
  applyLayout: (
    positions: Positions,
    layout: AppliedLayout,
    marks: Annotation[],
  ) => void;
  /** Back to the automatic arrangement. */
  resetLayout: () => void;
  /** Free labels, lines and frames. */
  annotations: Annotation[];
  /** The middle of what is in view, where a new annotation appears. */
  viewCenter: Point;
  setViewCenter: (viewCenter: Point) => void;
  /** At `at` (its middle), else in the middle of the view. */
  addAnnotation: (kind: AnnotationKind, at?: Point) => void;
  /** Gives a map without a Nautobot source this one; saving needs it. */
  adoptSourceId: (sourceId: string) => void;
  updateAnnotations: (ids: string[], patch: AnnotationPatch) => void;
  moveAnnotations: (places: Record<string, Point>) => void;
  removeAnnotations: (ids: string[]) => void;
  selectAnnotation: (id: string, additive: boolean) => void;
  selectAnnotations: (ids: string[]) => void;
  setSourceId: (sourceId: string) => void;
  setNextOrigin: (origin: ReadOrigin) => void;
  setCredentialId: (id: number | null) => void;
  putDevice: (device: MapDevice) => void;
  removeDevice: (name: string) => void;
  addManualLink: (link: Omit<ManualLink, "id">) => void;
  updateManualLink: (
    id: string,
    ports: { aPort: string; bPort: string },
  ) => void;
  removeManualLink: (id: string) => void;
  setView: (view: Partial<MapViewOptions>) => void;
  reset: () => void;
}

const NOTHING: Selection = { nodes: [], links: [] };

const EMPTY_MAP = {
  devices: [] as MapDevice[],
  manualLinks: [] as ManualLink[],
  selection: NOTHING,
  positions: null as Positions | null,
  layout: null as AppliedLayout | null,
  annotations: [] as Annotation[],
  linkStyles: [] as SavedLinkStyle[],
  nodeStyles: {} as Record<string, NodeStyle>,
  deviceFunctions: {} as Record<string, string>,
  savedMap: null as SavedMapInfo | null,
  savedSnapshot: null as string | null,
};

const EMPTY = {
  ...EMPTY_MAP,
  sourceId: "",
  nextOrigin: "nautobot" as ReadOrigin,
  credentialId: null as number | null,
  view: {
    hideNeighbors: false,
    direction: "LR",
  } as MapViewOptions,
  panelCollapsed: false,
  overviewOpen: true,
  showGrid: false,
  snapToGrid: false,
  generation: 0,
  viewCenter: { x: 0, y: 0 } as Point,
};

/** The user's own annotations: a template's go with the arrangement they belong to. */
const own = (annotations: Annotation[]) =>
  annotations.filter((a) => !a.templated);

const without = <T>(
  record: Record<string, T>,
  key: string,
): Record<string, T> =>
  Object.fromEntries(Object.entries(record).filter(([name]) => name !== key));

/** Manual links whose both ends are still on the map, as a device or as a neighbour. */
function stillOnMap(links: ManualLink[], devices: MapDevice[]): ManualLink[] {
  const names = new Set(
    devices
      .flatMap((d) => [d.name, ...d.links.map((l) => l.neighbor)])
      .map((n) => n.toLowerCase()),
  );
  return links.filter(
    (l) => names.has(l.a.toLowerCase()) && names.has(l.b.toLowerCase()),
  );
}

/** Whether there is something that is not saved. */
export function isDirty(state: TopologyMapState): boolean {
  return state.savedSnapshot === null
    ? state.devices.length > 0 || state.annotations.length > 0
    : snapshotOf(state) !== state.savedSnapshot;
}

/** Plain data only (no device output, no secret); what `utils/saved-map.ts` picks is saved. */
export const useTopologyMapStore = create<TopologyMapState>((set) => ({
  ...EMPTY,
  // Devices belong to one Nautobot source.
  setSourceId: (sourceId) =>
    set((state) => ({
      ...EMPTY_MAP,
      sourceId,
      generation: state.generation + 1,
    })),
  setNextOrigin: (nextOrigin) => set({ nextOrigin }),
  setCredentialId: (credentialId) => set({ credentialId }),
  putDevice: (device) =>
    set((state) => {
      const known = state.devices.some((d) => sameDevice(d.name, device.name));
      return {
        devices: known
          ? state.devices.map((d) =>
              sameDevice(d.name, device.name) ? device : d,
            )
          : [...state.devices, device],
      };
    }),
  removeDevice: (name) =>
    set((state) => {
      const devices = state.devices.filter((d) => !sameDevice(d.name, name));
      return {
        devices,
        // An empty map has no rows, nor the labels and lines of a template.
        layout: devices.length > 0 ? state.layout : null,
        annotations:
          devices.length > 0 ? state.annotations : own(state.annotations),
        nodeStyles: without(state.nodeStyles, name.toLowerCase()),
        deviceFunctions: without(state.deviceFunctions, name.toLowerCase()),
        linkStyles: state.linkStyles.filter((s) =>
          s.ref.ends.every((end) => !sameDevice(end.device, name)),
        ),
        // A removed device takes its manual links with it, even if a neighbour still names it.
        manualLinks: stillOnMap(state.manualLinks, devices).filter(
          (l) => !sameDevice(l.a, name) && !sameDevice(l.b, name),
        ),
        selection: {
          ...state.selection,
          nodes: state.selection.nodes.filter((n) => !sameDevice(n, name)),
          links: state.selection.links.filter((ref) =>
            ref.ends.every((end) => !sameDevice(end.device, name)),
          ),
        },
      };
    }),
  addManualLink: (link) =>
    set((state) =>
      state.manualLinks.length >= MAX_MANUAL_LINKS
        ? state
        : {
            manualLinks: [
              ...state.manualLinks,
              { ...link, id: crypto.randomUUID() },
            ],
          },
    ),
  updateManualLink: (id, ports) =>
    set((state) => ({
      manualLinks: state.manualLinks.map((l) =>
        l.id === id ? { ...l, ...ports } : l,
      ),
    })),
  removeManualLink: (id) =>
    set((state) => ({
      manualLinks: state.manualLinks.filter((l) => l.id !== id),
    })),
  // The rows of a template only fit its own direction.
  setView: (view) =>
    set((state) => {
      const turned =
        view.direction !== undefined && view.direction !== state.view.direction;
      return {
        view: { ...state.view, ...view },
        ...(turned && state.layout
          ? { layout: null, annotations: own(state.annotations) }
          : {}),
      };
    }),
  selectNode: (name, additive) =>
    set((state) => {
      if (!additive) return { selection: { nodes: [name], links: [] } };
      const { nodes, links, annotations } = state.selection;
      const others = nodes.filter((n) => !sameDevice(n, name));
      return {
        selection: {
          nodes: others.length < nodes.length ? others : [...nodes, name],
          links,
          annotations,
        },
      };
    }),
  selectLink: (links, index, additive) =>
    set((state) => {
      const refs = linkRefs(links);
      if (!additive) return { selection: { nodes: [], links: [refs[index]!] } };
      const chosen = selectedLinkIndexes(links, state.selection.links);
      const next = chosen.includes(index)
        ? chosen.filter((i) => i !== index)
        : [...chosen, index];
      return {
        selection: {
          ...state.selection,
          links: next.map((i) => refs[i]!),
        },
      };
    }),
  selectNodes: (nodes, annotations) =>
    set({ selection: { nodes, links: [], annotations } }),
  selectLinksOf: (links, names) =>
    set({
      selection: {
        nodes: [],
        links: linkRefs(links).filter((_ref, index) =>
          names.some(
            (n) =>
              sameDevice(n, links[index]!.a) || sameDevice(n, links[index]!.b),
          ),
        ),
      },
    }),
  selectAllLinks: (links) =>
    set({ selection: { nodes: [], links: linkRefs(links) } }),
  clearSelection: () => set({ selection: NOTHING }),
  setOverviewOpen: (overviewOpen) => set({ overviewOpen }),
  setShowGrid: (showGrid) => set({ showGrid }),
  setSnapToGrid: (snapToGrid) => set({ snapToGrid }),
  setPanelCollapsed: (panelCollapsed) => set({ panelCollapsed }),
  setPositions: (positions) => set({ positions }),
  applyLayout: (positions, layout, marks) =>
    set((state) => ({
      positions,
      layout,
      // The templates run from top to bottom.
      view: { ...state.view, direction: "TD" },
      annotations: [
        ...own(state.annotations).slice(0, MAX_ANNOTATIONS - marks.length),
        ...marks,
      ],
      selection: NOTHING,
    })),
  resetLayout: () =>
    set((state) => ({
      positions: null,
      layout: null,
      annotations: own(state.annotations),
      selection: NOTHING,
    })),
  setViewCenter: (viewCenter) => set({ viewCenter }),
  adoptSourceId: (sourceId) =>
    set((state) => (state.sourceId ? state : { sourceId })),
  addAnnotation: (kind, at) =>
    set((state) => {
      if (state.annotations.length >= MAX_ANNOTATIONS) return state;
      const added = newAnnotation(
        kind,
        at ?? state.viewCenter,
        crypto.randomUUID(),
      );
      return {
        annotations: [...state.annotations, added],
        selection: { nodes: [], links: [], annotations: [added.id] },
      };
    }),
  updateAnnotations: (ids, patch) =>
    set((state) => ({
      annotations: state.annotations.map((a) =>
        ids.includes(a.id) ? { ...a, ...patch } : a,
      ),
    })),
  moveAnnotations: (places) =>
    set((state) => ({
      annotations: state.annotations.map((a) =>
        places[a.id] ? { ...a, ...places[a.id] } : a,
      ),
    })),
  removeAnnotations: (ids) =>
    set((state) => ({
      annotations: state.annotations.filter((a) => !ids.includes(a.id)),
      selection: NOTHING,
    })),
  selectAnnotation: (id, additive) =>
    set((state) => {
      const chosen = additive ? (state.selection.annotations ?? []) : [];
      return {
        selection: {
          nodes: additive ? state.selection.nodes : [],
          links: additive ? state.selection.links : [],
          annotations: chosen.includes(id)
            ? chosen.filter((other) => other !== id)
            : [...chosen, id],
        },
      };
    }),
  selectAnnotations: (annotations) =>
    set({ selection: { nodes: [], links: [], annotations } }),
  setLinkStyle: (links, indexes, patch) =>
    set((state) => ({
      linkStyles: setLinkStyles(state.linkStyles, links, indexes, patch),
    })),
  resetLinkStyle: (links, indexes) =>
    set((state) => ({
      linkStyles: resetLinkStyles(state.linkStyles, links, indexes),
    })),
  setNodeStyle: (names, patch) =>
    set((state) => ({
      nodeStyles: {
        ...state.nodeStyles,
        ...Object.fromEntries(
          names.map((name) => {
            const key = name.toLowerCase();
            return [key, { ...state.nodeStyles[key], ...patch }];
          }),
        ),
      },
    })),
  resetNodeStyle: (names) =>
    set((state) => ({
      nodeStyles: names.reduce(
        (styles, name) => without(styles, name.toLowerCase()),
        state.nodeStyles,
      ),
    })),
  setDeviceFunction: (names, value) =>
    set((state) => {
      const keys = names.map((name) => name.toLowerCase());
      return {
        deviceFunctions:
          value === null
            ? keys.reduce(without, state.deviceFunctions)
            : {
                ...state.deviceFunctions,
                ...Object.fromEntries(keys.map((key) => [key, value])),
              },
      };
    }),
  renameDeviceFunction: (from, to) =>
    set((state) => {
      const value = state.deviceFunctions[from.toLowerCase()];
      if (value === undefined) return state;
      return {
        deviceFunctions: {
          ...without(state.deviceFunctions, from.toLowerCase()),
          [to.toLowerCase()]: value,
        },
      };
    }),
  loadMap: (map) =>
    set((state) => {
      const loaded = fromContent(map.content);
      return {
        ...EMPTY_MAP,
        ...loaded,
        savedMap: infoOf(map),
        savedSnapshot: snapshotOf(loaded),
        generation: state.generation + 1,
      };
    }),
  newMap: () =>
    set((state) => ({
      ...EMPTY_MAP,
      view: EMPTY.view,
      generation: state.generation + 1,
    })),
  markSaved: (map, snapshot) =>
    set({ savedMap: infoOf(map), savedSnapshot: snapshot }),
  renameSaved: (map, before) =>
    set((state) => {
      const open = state.savedMap;
      if (open?.id !== map.id) return state;
      const updatedAt =
        open.updatedAt === before ? map.updated_at : open.updatedAt;
      return { savedMap: { ...infoOf(map), updatedAt } };
    }),
  detachMap: (id) =>
    set((state) =>
      state.savedMap?.id === id
        ? { savedMap: null, savedSnapshot: null }
        : state,
    ),
  // The generation only grows, so that a late answer never finds its own again.
  reset: () => set((state) => ({ ...EMPTY, generation: state.generation + 1 })),
}));
