/**
 * Client-side mirror of the rules in backend/services/workflow_context/attribute_date.py. The
 * backend is the authority; this only gives the author the message before the save.
 */

const OUTPUT_DIRECTIVES = new Set("aAbBdefFGHIjmMpSTuUVwWyYzZ");
const MAX_FORMAT_LENGTH = 200;
const MAX_INPUT_FORMATS = 20;
const MAX_OFFSET_AMOUNT = 100_000;
const OFFSET_UNITS = new Set(["s", "min", "h", "d", "w", "mo", "y"]);

const NOW_START = /^\s*now\s*\(/i;
const NOW_EXPRESSION = /^\s*now\s*\(\s*\)((?:\s*[+-]\s*\d+\s*[a-z]+)*)\s*$/i;
const OFFSET_TERM = /([+-])\s*(\d+)\s*([a-z]+)/gi;

export const NOW_SYNTAX =
  "now() or now() + 30d (units: s, min, h, d, w, mo, y)";

/** An error message for an unusable strftime output format, or null when it is fine. */
export function validateOutputFormat(raw: string): string | null {
  const format = raw.trim();
  const message = "output_format must be a strftime format such as %Y-%m-%d.";
  if (!format) {
    return message;
  }
  if (format.length > MAX_FORMAT_LENGTH) {
    return `output_format is longer than ${MAX_FORMAT_LENGTH} characters.`;
  }
  let directives = 0;
  for (const match of format.matchAll(/%([\s\S]?)/g)) {
    const code = match[1];
    if (code === "%") {
      continue;
    }
    if (!OUTPUT_DIRECTIVES.has(code)) {
      return `${message} (unsupported or incomplete directive "%${code}")`;
    }
    directives += 1;
  }
  return directives === 0 ? message : null;
}

/** An error message for a source that looks like now() but is not valid, else null. */
export function validateNowSource(raw: string): string | null {
  if (!NOW_START.test(raw)) {
    return null;
  }
  const match = NOW_EXPRESSION.exec(raw);
  if (!match) {
    return `source_path is not a valid now() expression: use ${NOW_SYNTAX}.`;
  }
  for (const term of match[1].matchAll(OFFSET_TERM)) {
    const amount = Number(term[2]);
    if (
      !OFFSET_UNITS.has(term[3].toLowerCase()) ||
      amount > MAX_OFFSET_AMOUNT
    ) {
      return `The offset "${term[0]}" of now() is not valid: use ${NOW_SYNTAX}.`;
    }
  }
  return null;
}

/** An error message for the input-format list, or null when it is fine. */
export function validateInputFormats(
  formats: readonly string[],
): string | null {
  if (formats.length > MAX_INPUT_FORMATS) {
    return `input_formats takes at most ${MAX_INPUT_FORMATS} formats.`;
  }
  for (const format of formats) {
    if (format.length > MAX_FORMAT_LENGTH) {
      return `An input format is longer than ${MAX_FORMAT_LENGTH} characters.`;
    }
    if (!format.includes("%")) {
      return `Input format "${format}" must be a strptime format such as %d/%m/%Y.`;
    }
  }
  return null;
}

/** The same true/false forms the backend accepts (parse_bool_flag); anything else keeps the default. */
export function parseBoolFlag(raw: unknown, fallback: boolean): boolean {
  if (typeof raw === "boolean") {
    return raw;
  }
  if (typeof raw === "number") {
    return raw !== 0;
  }
  if (typeof raw === "string") {
    const text = raw.trim().toLowerCase();
    if (["1", "true", "yes", "on"].includes(text)) {
      return true;
    }
    if (["0", "false", "no", "off", ""].includes(text)) {
      return false;
    }
  }
  return fallback;
}
