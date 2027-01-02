/** Between the map in the store and the content of a saved map. */
import type { Annotation } from "../types/annotations";
import type { AppliedLayout } from "../types/layout";
import type { MapContent } from "../types/saved-map";
import type { LinkStyle, NodeStyle, SavedLinkStyle } from "../types/styles";
import type {
  ManualLink,
  MapDevice,
  MapViewOptions,
  Positions,
} from "../types/topology-map";

/** The part of the store that is saved: no credential, no selection. */
export interface MapState {
  sourceId: string;
  devices: MapDevice[];
  manualLinks: ManualLink[];
  view: MapViewOptions;
  positions: Positions | null;
  layout: AppliedLayout | null;
  annotations: Annotation[];
  linkStyles: SavedLinkStyle[];
  nodeStyles: Record<string, NodeStyle>;
  deviceFunctions: Record<string, string>;
}

/** As long as the server stores (`SavedDevice.error` and `notes`). */
const MAX_TEXT = 2000;
const MAX_NOTES = 100;

/** The server writes `null` for what was never set; here such a field is absent. */
const set = <T extends object>(values: T): T =>
  Object.fromEntries(
    Object.entries(values).filter(([, value]) => value !== null),
  ) as T;

export function toContent(state: MapState): MapContent {
  return {
    source_id: state.sourceId,
    devices: state.devices.map((d) => ({
      name: d.name,
      origin: d.origin,
      driver: d.driver,
      ip: d.ip,
      links: d.links,
      notes: d.notes.slice(0, MAX_NOTES).map((n) => n.slice(0, MAX_TEXT)),
      error: d.error?.slice(0, MAX_TEXT) ?? null,
    })),
    manual_links: state.manualLinks.map((l) => ({
      id: l.id,
      a: l.a,
      a_port: l.aPort,
      b: l.b,
      b_port: l.bPort,
    })),
    view: {
      hide_neighbors: state.view.hideNeighbors,
      direction: state.view.direction,
    },
    positions: state.positions,
    layout: state.layout,
    annotations: state.annotations,
    link_styles: state.linkStyles.map(({ ref, style }) => {
      const { endDirections, ...rest } = style;
      return {
        ref,
        style: endDirections
          ? { ...rest, end_directions: endDirections }
          : rest,
      };
    }),
    node_styles: state.nodeStyles,
    device_functions: state.deviceFunctions,
  };
}

export function fromContent(content: MapContent): MapState {
  return {
    sourceId: content.source_id,
    devices: content.devices.map((d) => ({
      ...d,
      status: d.error ? "error" : "ready",
    })),
    manualLinks: content.manual_links.map((l) => ({
      id: l.id,
      a: l.a,
      aPort: l.a_port,
      b: l.b,
      bPort: l.b_port,
    })),
    view: {
      hideNeighbors: content.view.hide_neighbors,
      direction: content.view.direction,
    },
    positions: content.positions,
    layout: content.layout ?? null,
    annotations: (content.annotations ?? []).map((annotation) => ({
      ...annotation,
      rising: annotation.rising ?? false,
    })),
    linkStyles: content.link_styles.map(({ ref, style }) => {
      const { end_directions: endDirections, ...rest } = style;
      return {
        ref,
        style: set<LinkStyle>(
          endDirections ? { ...rest, endDirections } : rest,
        ),
      };
    }),
    // Looked up by name in lower case; a map written through the API may differ.
    deviceFunctions: Object.fromEntries(
      Object.entries(content.device_functions ?? {}).map(([name, value]) => [
        name.toLowerCase(),
        value,
      ]),
    ),
    nodeStyles: Object.fromEntries(
      Object.entries(content.node_styles).map(([name, style]) => [
        name,
        set(style),
      ]),
    ),
  };
}

export const snapshotOf = (state: MapState) => JSON.stringify(toContent(state));
