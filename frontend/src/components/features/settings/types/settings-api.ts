export interface SettingRecord {
  id: number;
  key: string;
  value: Record<string, unknown>;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface SettingListResponse {
  settings: SettingRecord[];
  total: number;
}

export interface NautobotSourceValue {
  sourceId: string;
  url: string;
  tokenConfigured: boolean;
  credentialId: number | null;
  verifySsl: boolean;
}

export interface NautobotSourceConfig extends NautobotSourceValue {
  key: string;
  description: string | null;
  updatedAt: string;
  credentialName: string | null;
}

export interface SettingCreatePayload {
  key: string;
  value: Record<string, unknown>;
  description?: string;
}

export interface SettingUpdatePayload {
  value?: Record<string, unknown>;
  description?: string;
}

export interface ISESourceResponse {
  source_id: string;
  url: string;
  verify_ssl: boolean;
  timeout: number;
  credential_id: number | null;
  credential_name: string | null;
}

export interface ISESourceListResponse {
  sources: ISESourceResponse[];
  total: number;
}

export interface ISESourceCreatePayload {
  source_id: string;
  url: string;
  credential_id: number;
  verify_ssl: boolean;
  timeout: number;
}

export interface ISESourceUpdatePayload {
  url?: string;
  credential_id?: number;
  verify_ssl?: boolean;
  timeout?: number;
}

export interface ISETestConnectionResponse {
  success: boolean;
  message: string;
}

export interface CatalystCenterSourceResponse {
  source_id: string;
  url: string;
  verify_ssl: boolean;
  timeout: number;
  credential_id: number | null;
  credential_name: string | null;
}

export interface CatalystCenterSourceListResponse {
  sources: CatalystCenterSourceResponse[];
  total: number;
}

export interface CatalystCenterSourceCreatePayload {
  source_id: string;
  url: string;
  credential_id: number;
  verify_ssl: boolean;
  timeout: number;
}

export interface CatalystCenterSourceUpdatePayload {
  url?: string;
  credential_id?: number;
  verify_ssl?: boolean;
  timeout?: number;
}

export interface CatalystCenterTestConnectionResponse {
  success: boolean;
  message: string;
  release?: string | null;
}

export interface AciSourceResponse {
  source_id: string;
  url: string;
  verify_ssl: boolean;
  timeout: number;
  credential_id: number | null;
  credential_name: string | null;
}

export interface AciSourceListResponse {
  sources: AciSourceResponse[];
  total: number;
}

export interface AciSourceCreatePayload {
  source_id: string;
  url: string;
  credential_id: number;
  verify_ssl: boolean;
  timeout: number;
}

export interface AciSourceUpdatePayload {
  url?: string;
  credential_id?: number;
  verify_ssl?: boolean;
  timeout?: number;
}

export interface AciTestConnectionResponse {
  success: boolean;
  message: string;
  /** APIC software version reported at login, e.g. "6.1(4h)". */
  version?: string | null;
}

export interface SourceTestConnectionResponse {
  success: boolean;
  message: string;
}

/**
 * Test either a saved source (`{ source_id }`) or unsaved dialog values
 * (`{ url, credential_id, verify_ssl, timeout }`) — never both (backend XOR).
 */
export type SourceTestConnectionPayload =
  | { source_id: string }
  | { url: string; credential_id: number; verify_ssl: boolean; timeout: number };

export interface PyATSSourceResponse {
  source_id: string;
  url: string;
  verify_ssl: boolean;
  timeout: number;
  credential_id: number | null;
  credential_name: string | null;
}

export interface PyATSSourceListResponse {
  sources: PyATSSourceResponse[];
  total: number;
}

export interface PyATSSourceCreatePayload {
  source_id: string;
  url: string;
  credential_id: number;
  verify_ssl: boolean;
  timeout: number;
}

export interface PyATSSourceUpdatePayload {
  url?: string;
  credential_id?: number;
  verify_ssl?: boolean;
  timeout?: number;
}

export interface PyATSTestConnectionResponse {
  success: boolean;
  message: string;
}

/** The TTP source is the same shape as pyATS: a shim URL and a token credential. */
export type TtpSourceResponse = PyATSSourceResponse;
export type TtpSourceListResponse = PyATSSourceListResponse;
export type TtpSourceCreatePayload = PyATSSourceCreatePayload;
export type TtpSourceUpdatePayload = PyATSSourceUpdatePayload;
export type TtpTestConnectionResponse = PyATSTestConnectionResponse;

export interface TtpTemplateListResponse {
  templates: string[];
  problem: string | null;
}

export interface MattermostSourceResponse {
  source_id: string;
  url: string;
  verify_ssl: boolean;
  timeout: number;
  credential_id: number | null;
  credential_name: string | null;
}

export interface MattermostSourceListResponse {
  sources: MattermostSourceResponse[];
  total: number;
}

export interface MattermostSourceCreatePayload {
  source_id: string;
  url: string;
  credential_id: number;
  verify_ssl: boolean;
  timeout: number;
}

export interface MattermostSourceUpdatePayload {
  url?: string;
  credential_id?: number;
  verify_ssl?: boolean;
  timeout?: number;
}

export interface MattermostTestConnectionResponse {
  success: boolean;
  message: string;
}

export interface BatfishSourceResponse {
  source_id: string;
  host: string;
  port: number;
}

export interface BatfishSourceListResponse {
  sources: BatfishSourceResponse[];
  total: number;
}

export interface BatfishSourceCreatePayload {
  source_id: string;
  host: string;
  port: number;
}

export interface BatfishSourceUpdatePayload {
  host?: string;
  port?: number;
}

export interface BatfishTestConnectionResponse {
  success: boolean;
  message: string;
}

/**
 * Test either a saved source (`{ source_id }`) or unsaved dialog values
 * (`{ host, port }`) — never both. Deliberately its own type, not a reuse of
 * `SourceTestConnectionPayload`: the Batfish coordinator has no
 * credential/verify_ssl/timeout, so its inline shape doesn't fit that one.
 */
export type BatfishTestConnectionPayload =
  | { source_id: string }
  | { host: string; port: number };

export interface BatfishNetworksResponse {
  networks: string[];
}

export interface BatfishSnapshotInfo {
  name: string;
  created_at: string | null;
}

/** Sorted most-recent-first by created_at -- the first entry is the latest snapshot. */
export interface BatfishSnapshotsResponse {
  snapshots: BatfishSnapshotInfo[];
}

export interface BatfishNetworkSummary {
  name: string;
  /** null when the snapshots of this network could not be listed (`unavailable`). */
  snapshot_count: number | null;
  unavailable: boolean;
  /** Creation time of the newest snapshot (ISO UTC), null when there is none. */
  latest_snapshot_at: string | null;
  /** Snapshot marked as the network's baseline, null when there is none. */
  baseline_snapshot?: string | null;
  /** The marked snapshot is gone, or another one took its name. */
  baseline_missing?: boolean;
}

export interface BatfishNetworkSummariesResponse {
  networks: BatfishNetworkSummary[];
}

export interface BatfishDeleteSnapshotsResponse {
  deleted: string[];
  failed: string[];
}

export interface BatfishSnapshotDevice {
  device: string;
  ip_addresses: string[];
}

export interface BatfishSnapshotDevicesResponse {
  snapshot: string;
  devices: BatfishSnapshotDevice[];
  ips_unavailable: boolean;
  truncated: boolean;
}

export type AgentTransport = "http" | "redis";

export interface AgentSourceResponse {
  source_id: string;
  transport: AgentTransport;
  agent_id: string;
  url: string | null;
  credential_id: number | null;
  credential_name: string | null;
  max_concurrency: number;
  max_request_bytes: number;
  max_timeout_seconds: number;
}

export interface AgentSourceListResponse {
  sources: AgentSourceResponse[];
  total: number;
}

export interface AgentSourceCreatePayload {
  source_id: string;
  transport: AgentTransport;
  agent_id: string;
  url?: string | null;
  credential_id: number;
  max_concurrency: number;
  max_request_bytes: number;
  max_timeout_seconds: number;
}

export interface AgentSourceUpdatePayload {
  transport?: AgentTransport;
  agent_id?: string;
  url?: string | null;
  credential_id?: number;
  max_concurrency?: number;
  max_request_bytes?: number;
  max_timeout_seconds?: number;
}

/** Tests a saved source: the encrypted echo needs the stored secret, never form values. */
export interface AgentTestConnectionPayload {
  source_id: string;
}

export interface AgentTestConnectionResponse {
  success: boolean;
  message: string;
  latency_ms: number | null;
}

export interface AgentStatusResponse {
  transport: AgentTransport;
  /** null = unknown (HTTP agents have no heartbeat, or Redis could not be read). */
  online: boolean | null;
  version: string | null;
  handlers: string[];
  last_heartbeat: number | null;
  message: string;
}
