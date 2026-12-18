import type { StaticAttributeDef } from "../types/workflow-persistence";
import { toNumericId } from "./workflow-export";

/**
 * A workflow's `type: "reference"` run inputs carry a default that is an inventory id or a credential
 * name of the source system. They are handled like step settings: each default becomes a stand-in
 * node (`inventory_id` / `credential_reference`) so the importer asks for it through the same
 * collectors, and the remapped values are written back afterwards.
 */

const MARKER = "static-attribute";

function isReferenceWithDefault(attribute: StaticAttributeDef): boolean {
  if (attribute.type !== "reference" || attribute.default === undefined || attribute.default === "") {
    return false;
  }
  if (attribute.ref_kind === "inventory") {
    const id = toNumericId(attribute.default);
    return Number.isInteger(id) && id > 0;
  }
  return attribute.ref_kind === "credential" && typeof attribute.default === "string";
}

export function staticAttributeReferenceNodes(
  attributes: readonly StaticAttributeDef[],
): Record<string, unknown>[] {
  const nodes: Record<string, unknown>[] = [];
  attributes.forEach((attribute, index) => {
    if (!isReferenceWithDefault(attribute)) return;
    const pluginConfig =
      attribute.ref_kind === "inventory"
        ? { inventory_id: toNumericId(attribute.default) }
        : { credential_reference: attribute.default };
    nodes.push({ id: `${MARKER}:${index}`, data: { kind: MARKER, title: attribute.name, pluginConfig } });
  });
  return nodes;
}

/** `nodes` are the stand-ins from `staticAttributeReferenceNodes`, after the remaps were applied. */
export function applyNodesToStaticAttributes(
  attributes: readonly StaticAttributeDef[],
  nodes: readonly Record<string, unknown>[],
): StaticAttributeDef[] {
  const byIndex = new Map<number, Record<string, unknown>>();
  for (const node of nodes) {
    const id = typeof node.id === "string" ? node.id : "";
    if (!id.startsWith(`${MARKER}:`)) continue;
    const data = node.data as { pluginConfig?: Record<string, unknown> } | undefined;
    if (data?.pluginConfig) byIndex.set(Number(id.slice(MARKER.length + 1)), data.pluginConfig);
  }
  return attributes.map((attribute, index) => {
    const config = byIndex.get(index);
    if (!config) return attribute;
    const value = attribute.ref_kind === "inventory" ? config.inventory_id : config.credential_reference;
    if (value === null || value === undefined || value === "") {
      const rest = { ...attribute };
      delete rest.default;
      return rest;
    }
    if (attribute.ref_kind === "inventory" && toNumericId(attribute.default) === value) return attribute;
    return { ...attribute, default: value as StaticAttributeDef["default"] };
  });
}
