export type DefaultsMode = "manual" | "git";

export interface AttributeFieldSpec {
  enabled: boolean;
  /** Ask for the value when a run starts; the saved value pre-fills the question. */
  ask?: boolean;
  value: string;
}

/** A pick-several value: tags. */
export interface ListFieldSpec {
  enabled: boolean;
  /** Ask for the value when a run starts; the saved value pre-fills the question. */
  ask?: boolean;
  value: string[];
}

/**
 * A custom field value with the type Nautobot expects: text, a number or boolean, a list
 * (multi-select, JSON array) or a JSON object. A text input holds a string until Save.
 */
export type CustomFieldValueType =
  | string
  | number
  | boolean
  | unknown[]
  | { [key: string]: unknown };

export interface CustomFieldSpec {
  enabled: boolean;
  /** Ask for the value when a run starts; the saved value pre-fills the question. */
  ask?: boolean;
  value: CustomFieldValueType;
}

export interface DeviceTypeDefaultSpec {
  enabled: boolean;
  /** Ask for the value when a run starts; the saved value pre-fills the question. */
  ask?: boolean;
  model: string;
  manufacturer: string;
}

export interface InterfaceDefaultSpec {
  id: string;
  name: string;
  type: string;
  status: string;
  description: string;
  ip_addresses: string[];
}

export interface AttributesConfig {
  role: AttributeFieldSpec;
  status: AttributeFieldSpec;
  location: AttributeFieldSpec;
  platform: AttributeFieldSpec;
  secrets_group: AttributeFieldSpec;
  tenant: AttributeFieldSpec;
  software_version: AttributeFieldSpec;
  serial: AttributeFieldSpec;
  asset_tag: AttributeFieldSpec;
  tags: ListFieldSpec;
  device_type: DeviceTypeDefaultSpec;
  rack: AttributeFieldSpec;
  face: AttributeFieldSpec;
  position: AttributeFieldSpec;
  /** Type for every interface in the bag that has none; no other interface field is touched. */
  interface_type: AttributeFieldSpec;
  custom_fields: Record<string, CustomFieldSpec>;
  interfaces: InterfaceDefaultSpec[];
}

export interface GitDefaultsConfig {
  git_repository_id: number | null;
  filename_pattern: string;
  directory: string;
}

type ScalarAttributeKey =
  | "role"
  | "status"
  | "location"
  | "platform"
  | "secrets_group"
  | "tenant"
  | "software_version"
  | "serial"
  | "asset_tag"
  | "rack"
  | "face"
  | "position";

interface FieldDefinition {
  key: ScalarAttributeKey;
  label: string;
  placeholder: string;
}

/** Every scalar field usable as a default value — none are required (they're defaults). */
export const OPTIONAL_ATTRIBUTE_FIELD_DEFINITIONS = [
  { key: "role", label: "Role", placeholder: "Network" },
  { key: "status", label: "Status", placeholder: "Active" },
  { key: "location", label: "Location", placeholder: "City A" },
  { key: "platform", label: "Platform", placeholder: "cisco_ios" },
  { key: "secrets_group", label: "Secrets group", placeholder: "Network Devices SSH" },
  { key: "tenant", label: "Tenant", placeholder: "" },
  { key: "software_version", label: "Software version", placeholder: "17.9.1" },
  { key: "serial", label: "Serial number", placeholder: "" },
  { key: "asset_tag", label: "Asset tag", placeholder: "AST-0001" },
] as const satisfies ReadonlyArray<FieldDefinition>;

/** All-or-nothing rack placement group, same pattern as Add to Nautobot. */
export const RACK_FIELD_DEFINITIONS = [
  { key: "rack", label: "Rack", placeholder: "Rack-01" },
  { key: "face", label: "Face", placeholder: "front or rear" },
  { key: "position", label: "Position", placeholder: "12" },
] as const satisfies ReadonlyArray<FieldDefinition>;
