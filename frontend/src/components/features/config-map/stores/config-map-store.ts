import { create } from "zustand";

import type { ConfigKind, SelectedDevice } from "../types/config-map";

/** How the user left the map of one file. */
export interface MapView {
  key: string;
  query: string;
  /** Ids of the folded nodes; null until the map was left once. */
  folded: string[] | null;
}

interface ConfigMapState {
  sourceId: string;
  repository: string;
  kind: ConfigKind;
  device: SelectedDevice | null;
  view: MapView | null;
  setSourceId: (sourceId: string) => void;
  setRepository: (repository: string) => void;
  setKind: (kind: ConfigKind) => void;
  setDevice: (device: SelectedDevice) => void;
  setView: (view: MapView) => void;
  reset: () => void;
}

const EMPTY = {
  sourceId: "",
  repository: "",
  kind: "running" as ConfigKind,
  device: null,
  view: null,
};

/** Keeps the page while the user visits other pages. Memory only: a reload or logout clears it. */
export const useConfigMapStore = create<ConfigMapState>((set) => ({
  ...EMPTY,
  // A device belongs to one source.
  setSourceId: (sourceId) => set({ sourceId, device: null }),
  setRepository: (repository) => set({ repository }),
  setKind: (kind) => set({ kind }),
  setDevice: (device) => set({ device }),
  setView: (view) => set({ view }),
  reset: () => set(EMPTY),
}));
