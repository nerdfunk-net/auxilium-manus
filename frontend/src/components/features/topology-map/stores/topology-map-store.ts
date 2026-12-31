import { create } from "zustand";

import type { LinkStyle, NodeStyle, SavedLinkStyle } from "../types/styles";
import {
  type DiagramLink,
  type ManualLink,
  MAX_MANUAL_LINKS,
  type MapDevice,
  type MapViewOptions,
  type Positions,
  type ReadOrigin,
  sameDevice,
  type Selection,
} from "../types/topology-map";
import {
  linkRefs,
  resetLinkStyles,
  selectedLinkIndexes,
  setLinkStyles,
} from "../utils/link-identity";

interface TopologyMapState {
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
  /** Replaces the selection by these devices. */
  selectNodes: (names: string[]) => void;
  selectLinksOf: (links: DiagramLink[], names: string[]) => void;
  selectAllLinks: (links: DiagramLink[]) => void;
  clearSelection: () => void;
  /** Where the user left the devices; `null` while the map arranges itself. */
  positions: Positions | null;
  setPositions: (positions: Positions | null) => void;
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
  linkStyles: [] as SavedLinkStyle[],
  nodeStyles: {} as Record<string, NodeStyle>,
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
};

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

/** Plain data only (no device output, no secret), so a map can be saved later. Memory only. */
export const useTopologyMapStore = create<TopologyMapState>((set) => ({
  ...EMPTY,
  // Devices belong to one Nautobot source.
  setSourceId: (sourceId) => set({ ...EMPTY_MAP, sourceId }),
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
        nodeStyles: without(state.nodeStyles, name.toLowerCase()),
        linkStyles: state.linkStyles.filter((s) =>
          s.ref.ends.every((end) => !sameDevice(end.device, name)),
        ),
        // A removed device takes its manual links with it, even if a neighbour still names it.
        manualLinks: stillOnMap(state.manualLinks, devices).filter(
          (l) => !sameDevice(l.a, name) && !sameDevice(l.b, name),
        ),
        selection: {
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
  setView: (view) => set((state) => ({ view: { ...state.view, ...view } })),
  selectNode: (name, additive) =>
    set((state) => {
      if (!additive) return { selection: { nodes: [name], links: [] } };
      const { nodes, links } = state.selection;
      const others = nodes.filter((n) => !sameDevice(n, name));
      return {
        selection: {
          nodes: others.length < nodes.length ? others : [...nodes, name],
          links,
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
          nodes: state.selection.nodes,
          links: next.map((i) => refs[i]!),
        },
      };
    }),
  selectNodes: (nodes) => set({ selection: { nodes, links: [] } }),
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
  reset: () => set(EMPTY),
}));
