import { makeSourceConfig } from "./source-config";

const source = makeSourceConfig("ttp_source_id");

/** Config key for the TTP source reference stored on workflow step nodes. */
export const TTP_SOURCE_ID_KEY = source.key;
export const ttpSourceIdFromConfig = source.idFromConfig;

/** Config key for the template file name (in the templates repository's `ttp/` folder). */
export const TTP_TEMPLATE_KEY = "ttp_template";

export function ttpTemplateFromConfig(config: Record<string, unknown>): string {
  const raw = config[TTP_TEMPLATE_KEY];
  return typeof raw === "string" ? raw : "";
}
