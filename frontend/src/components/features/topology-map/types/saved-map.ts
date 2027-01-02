/** Saved maps as the server stores them (backend `models/topology_maps.py`). */
import type { Visibility } from "@/components/shared/saved-items/types";

import type { Annotation } from "./annotations";
import type { AppliedLayout } from "./layout";
import type { LinkRef, NodeStyle, LinkStyle } from "./styles";
import type {
  MapViewOptions,
  NeighborLink,
  Positions,
  ReadOrigin,
} from "./topology-map";

export interface MapContent {
  source_id: string;
  devices: {
    name: string;
    origin: ReadOrigin;
    driver: string;
    ip: string | null;
    links: NeighborLink[];
    notes: string[];
    error: string | null;
  }[];
  manual_links: {
    id: string;
    a: string;
    a_port: string;
    b: string;
    b_port: string;
  }[];
  view: { hide_neighbors: boolean; direction: MapViewOptions["direction"] };
  positions: Positions | null;
  layout?: AppliedLayout | null;
  annotations?: Annotation[];
  link_styles: {
    ref: LinkRef;
    style: Omit<LinkStyle, "endDirections"> & {
      end_directions?: LinkStyle["endDirections"];
    };
  }[];
  node_styles: Record<string, NodeStyle>;
  device_functions?: Record<string, string>;
}

export interface TopologyMapSummary {
  id: number;
  name: string;
  creator_id: number | null;
  creator_username: string | null;
  description: string | null;
  folder: string | null;
  visibility: Visibility;
  created_at: string;
  updated_at: string;
}

export interface TopologyMapDetail extends TopologyMapSummary {
  content: MapContent;
}

export interface TopologyMapCreate {
  name: string;
  description?: string;
  folder: string;
  visibility: Visibility;
  content: MapContent;
}

export type TopologyMapUpdate = Partial<TopologyMapCreate> & {
  /** The `updated_at` this editor loaded; a newer row on the server makes the save a 409. */
  expected_updated_at?: string;
};
