import type { LinkRef } from "./styles";

/** Where a device's links are read from: Nautobot's cables or the device itself. */
export type ReadOrigin = "nautobot" | "live";

export type LinkOrigin = "cable" | "cdp" | "lldp" | "manual";

export interface NeighborLink {
  local_port: string;
  neighbor: string;
  neighbor_port: string;
  neighbor_ip: string | null;
  via: "cable" | "cdp" | "lldp";
  in_inventory: boolean;
  /** Why a live neighbour could not be matched: unclear, which is not "not there". */
  inventory_note?: string | null;
}

export interface NeighborsResponse {
  name: string;
  ip: string | null;
  links: NeighborLink[];
  notes: string[];
}

export interface MapDevice {
  name: string;
  origin: ReadOrigin;
  /** The user's device type for a platform the inventory does not map. */
  driver: string;
  status: "loading" | "ready" | "error";
  error: string | null;
  ip: string | null;
  links: NeighborLink[];
  notes: string[];
}

export interface ManualLink {
  id: string;
  a: string;
  aPort: string;
  b: string;
  bPort: string;
}

export interface MapViewOptions {
  hideNeighbors: boolean;
  direction: "LR" | "TD";
}

/** What the right panel works on: device names and links. */
export interface Selection {
  nodes: string[];
  links: LinkRef[];
  /** Labels, lines and frames; selected on their own, not with devices or links. */
  annotations?: string[];
}

export interface Point {
  x: number;
  y: number;
}

/** Top-left corners of the devices, by their map key. */
export type Positions = Record<string, Point>;

export interface DiagramRequest {
  devices: { name: string; ip: string | null; links: NeighborLink[] }[];
  manual_links: { a: string; a_port: string; b: string; b_port: string }[];
  hide_neighbors: boolean;
}

export interface DiagramNode {
  /** Unique in one answer; the links name it. */
  id: string;
  name: string;
  added: boolean;
  in_inventory: boolean;
  /** The name to add it by; the drawn name may be a longer one a device reported. */
  inventory_name?: string | null;
  inventory_note?: string | null;
}

export interface DiagramLink {
  a_id: string;
  a: string;
  a_port: string;
  a_label: string;
  b_id: string;
  b: string;
  b_port: string;
  b_label: string;
  via: LinkOrigin[];
}

export interface Diagram {
  nodes: DiagramNode[];
  links: DiagramLink[];
  omitted_nodes: number;
  omitted_links: number;
}

/** The device types a live read has commands for (backend `services/neighbors/catalogue.py`). */
export const DEVICE_DRIVERS = [
  "arista_eos",
  "cisco_ios",
  "cisco_nxos",
  "cisco_xe",
  "cisco_xr",
  "juniper_junos",
] as const;

export const MAX_DEVICES = 100;
/** As many as the server draws (backend `MAX_MANUAL_LINKS`). */
export const MAX_MANUAL_LINKS = 200;

/** Device names are compared as the server does: without case. */
export const sameDevice = (a: string, b: string) =>
  a.toLowerCase() === b.toLowerCase();

/** What is drawn while there is no device, so that items can be placed at any time. */
export const NO_DEVICES: Diagram = {
  nodes: [],
  links: [],
  omitted_nodes: 0,
  omitted_links: 0,
};
