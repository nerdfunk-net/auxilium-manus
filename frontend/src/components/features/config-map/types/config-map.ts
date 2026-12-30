export type ConfigKind = "running" | "startup";

/** One config line (redacted by the server) with the lines indented below it. */
export interface ConfigNode {
  text: string;
  children: ConfigNode[];
  /** A subsection the map adds, such as "Static routes": not a config line. */
  heading?: boolean;
}

export interface ConfigGroup {
  name: string;
  children: ConfigNode[];
}

export interface ConfigMapData {
  title: string;
  repository: string;
  committed_at: string | null;
  groups: ConfigGroup[];
}

export interface ConfigRepository {
  name: string;
  kinds: ConfigKind[];
}

export interface SelectedDevice {
  id: string;
  name: string;
}
