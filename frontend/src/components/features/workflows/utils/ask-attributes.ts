import {
  parseAttributesConfig,
  modeFromConfig,
} from "@/components/features/workflow-steps/set-default-attributes/set-default-attributes-config";
import type {
  AttributesConfig,
  CustomFieldSpec,
} from "@/components/features/workflow-steps/set-default-attributes/types";
import { nautobotSourceIdFromConfig } from "@/components/features/workflow-steps/shared/nautobot-source-config";

import type { CanvasNodeLike } from "./device-param-hints";

const STEP_KIND = "set-default-attributes";
const INVALID_KEY = "__invalid__";

/** The askable fields with a single text value, in the order they are asked. */
export const ASK_SCALAR_FIELDS = [
  ["role", "Role"],
  ["status", "Status"],
  ["location", "Location"],
  ["platform", "Platform"],
  ["secrets_group", "Secrets group"],
  ["tenant", "Tenant"],
  ["software_version", "Software version"],
  ["serial", "Serial number"],
  ["asset_tag", "Asset tag"],
  ["rack", "Rack"],
  ["face", "Face"],
  ["position", "Position"],
  ["interface_type", "Type for interfaces without one"],
] as const;

/** What one Set Default Attributes step asks when a run starts. */
export interface AskAttributesConfig {
  title: string;
  sourceId: string;
  attributes: AttributesConfig;
}

/** The value of an ``attributes`` run input, in the shape of the git ``devices:`` block. */
export interface AttributeAnswers {
  [key: string]: unknown;
  tags?: string[];
  device_type?: { model: string; manufacturer: { name?: string } };
  custom_fields?: Record<string, unknown>;
}

export const EMPTY_ASK_CONFIGS: Record<string, AskAttributesConfig> = {};

export function askedCustomFields(attributes: AttributesConfig): [string, CustomFieldSpec][] {
  return Object.entries(attributes.custom_fields).filter(([, spec]) => spec.ask);
}

function asksSomething(attributes: AttributesConfig): boolean {
  return (
    ASK_SCALAR_FIELDS.some(([key]) => attributes[key].ask) ||
    Boolean(attributes.tags.ask || attributes.device_type.ask) ||
    askedCustomFields(attributes).length > 0
  );
}

/** Keyed by node id, which is also the name of the step's run input. */
export function computeAskAttributeConfigs(
  nodes: CanvasNodeLike[],
): Record<string, AskAttributesConfig> {
  const configs: Record<string, AskAttributesConfig> = {};
  for (const node of nodes) {
    const config = node.data?.pluginConfig;
    if (node.data?.kind !== STEP_KIND || !node.id || !config) continue;
    if (modeFromConfig(config) !== "manual") continue;
    const attributes = parseAttributesConfig(config);
    if (!asksSomething(attributes)) continue;
    configs[node.id] = {
      title: node.data.title?.trim() || "Set Default Attributes",
      sourceId: nautobotSourceIdFromConfig(config),
      attributes,
    };
  }
  return configs;
}

/** The message of a value the answers form could not accept, else ``null``. */
export function invalidAnswersMessage(value: unknown): string | null {
  if (!value || typeof value !== "object") return null;
  const message = (value as Record<string, unknown>)[INVALID_KEY];
  return typeof message === "string" ? message : null;
}

export function invalidAnswers(message: string, draft: AttributeAnswers) {
  return { [INVALID_KEY]: message, draft };
}

/** Every asked field: what was given before (blank included), else the step's saved value. */
export function answersFor(config: AskAttributesConfig, value: unknown): AttributeAnswers {
  if (invalidAnswersMessage(value) !== null) {
    return (value as { draft: AttributeAnswers }).draft;
  }
  const given = (value && typeof value === "object" ? value : {}) as AttributeAnswers;
  const { attributes } = config;
  const answers: AttributeAnswers = {};

  // A stored blank is an answer ("leave the device alone"), so test for presence, not value.
  for (const [key] of ASK_SCALAR_FIELDS) {
    if (attributes[key].ask) answers[key] = key in given ? given[key] : attributes[key].value;
  }
  if (attributes.tags.ask) {
    const tags = "tags" in given ? given.tags : attributes.tags.value;
    answers.tags = Array.isArray(tags) ? tags : [];
  }
  if (attributes.device_type.ask) {
    const { model, manufacturer } = attributes.device_type;
    const stored = given.device_type;
    answers.device_type =
      "device_type" in given
        ? { model: stored?.model ?? "", manufacturer: stored?.manufacturer ?? {} }
        : { model, manufacturer: manufacturer ? { name: manufacturer } : {} };
  }
  const fields = askedCustomFields(attributes);
  if (fields.length > 0) {
    const givenFields = given.custom_fields ?? {};
    answers.custom_fields = Object.fromEntries(
      fields.map(([name, spec]) => [
        name,
        name in givenFields ? givenFields[name] : spec.value,
      ]),
    );
  }
  return answers;
}

/**
 * The run inputs a schedule is saved with. A new schedule stores every question it shows; an
 * existing one keeps exactly what it stores plus what was changed, so that a rename does not
 * turn the step's saved values into answers.
 */
export function scheduleAnswers(
  values: Record<string, unknown>,
  configs: Record<string, AskAttributesConfig>,
  { isNew }: { isNew: boolean },
): { inputs: Record<string, unknown>; problem: string | null } {
  const inputs = { ...values };
  for (const [name, config] of Object.entries(configs)) {
    const problem = invalidAnswersMessage(inputs[name]);
    if (problem) return { inputs, problem };
    if (isNew) inputs[name] = answersFor(config, inputs[name]);
  }
  return { inputs, problem: null };
}
