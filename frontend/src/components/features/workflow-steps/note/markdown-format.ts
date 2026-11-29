/**
 * Pure Markdown edits for the note toolbar: each takes the text and the textarea selection and
 * returns the new text plus the selection to restore, so the panel stays a thin wrapper.
 */

export type MarkdownFormat =
  | "bold"
  | "italic"
  | "strikethrough"
  | "code"
  | "link"
  | "h1"
  | "h2"
  | "h3"
  | "bullet"
  | "numbered"
  | "quote";

export interface FormatResult {
  text: string;
  selectionStart: number;
  selectionEnd: number;
}

const WRAP_MARKERS: Partial<Record<MarkdownFormat, string>> = {
  bold: "**",
  italic: "*",
  strikethrough: "~~",
  code: "`",
};

const WRAP_PLACEHOLDERS: Partial<Record<MarkdownFormat, string>> = {
  bold: "bold text",
  italic: "italic text",
  strikethrough: "struck text",
  code: "code",
};

const HEADING_LEVELS: Partial<Record<MarkdownFormat, number>> = { h1: 1, h2: 2, h3: 3 };

const LINK_URL_PLACEHOLDER = "https://";
const LINK_TEXT_PLACEHOLDER = "link text";

function runLength(text: string, from: number, step: 1 | -1, char: string): number {
  let count = 0;
  let index = step === 1 ? from : from - 1;
  while (index >= 0 && index < text.length && text[index] === char) {
    count += 1;
    index += step;
  }
  return count;
}

function toggleWrap(text: string, start: number, end: number, format: MarkdownFormat): FormatResult {
  const marker = WRAP_MARKERS[format] ?? "";
  const char = marker[0];
  const before = runLength(text, start, -1, char);
  const after = runLength(text, end, 1, char);
  // "***x***" is bold + italic, so a run of three also counts as wrapped for * and **.
  const wrapped =
    before === after && (before === marker.length || (char === "*" && before === 3));
  if (wrapped && start !== end) {
    const len = marker.length;
    return {
      text: text.slice(0, start - len) + text.slice(start, end) + text.slice(end + len),
      selectionStart: start - len,
      selectionEnd: end - len,
    };
  }
  const inner = start === end ? (WRAP_PLACEHOLDERS[format] ?? "") : text.slice(start, end);
  return {
    text: text.slice(0, start) + marker + inner + marker + text.slice(end),
    selectionStart: start + marker.length,
    selectionEnd: start + marker.length + inner.length,
  };
}

function insertLink(text: string, start: number, end: number): FormatResult {
  const label = start === end ? LINK_TEXT_PLACEHOLDER : text.slice(start, end);
  const inserted = `[${label}](${LINK_URL_PLACEHOLDER})`;
  const next = text.slice(0, start) + inserted + text.slice(end);
  if (start === end) {
    return { text: next, selectionStart: start + 1, selectionEnd: start + 1 + label.length };
  }
  const urlStart = start + label.length + 3;
  return {
    text: next,
    selectionStart: urlStart,
    selectionEnd: urlStart + LINK_URL_PLACEHOLDER.length,
  };
}

type LineRule = {
  matches: (line: string) => boolean;
  strip: (line: string) => string;
  add: (line: string, index: number) => string;
};

function headingRule(level: number): LineRule {
  const prefix = `${"#".repeat(level)} `;
  const anyHeading = /^#{1,6} /;
  return {
    matches: (line) => line.startsWith(prefix),
    strip: (line) => line.slice(prefix.length),
    // Replaces another heading level instead of stacking "## # title".
    add: (line) => prefix + line.replace(anyHeading, ""),
  };
}

function prefixRule(prefix: string): LineRule {
  return {
    matches: (line) => line.startsWith(prefix),
    strip: (line) => line.slice(prefix.length),
    add: (line) => prefix + line,
  };
}

const NUMBERED_PREFIX = /^\d+\. /;

const NUMBERED_RULE: LineRule = {
  matches: (line) => NUMBERED_PREFIX.test(line),
  strip: (line) => line.replace(NUMBERED_PREFIX, ""),
  add: (line, index) => `${index + 1}. ${line}`,
};

function lineRuleFor(format: MarkdownFormat): LineRule | null {
  const level = HEADING_LEVELS[format];
  if (level) return headingRule(level);
  if (format === "bullet") return prefixRule("- ");
  if (format === "quote") return prefixRule("> ");
  if (format === "numbered") return NUMBERED_RULE;
  return null;
}

/** Applies `rule` to every line the selection touches; removes it when all of them have it. */
function toggleLines(text: string, start: number, end: number, rule: LineRule): FormatResult {
  const blockStart = text.lastIndexOf("\n", start - 1) + 1;
  const newlineAfter = text.indexOf("\n", end > start && text[end - 1] === "\n" ? end - 1 : end);
  const blockEnd = newlineAfter === -1 ? text.length : newlineAfter;
  const lines = text.slice(blockStart, blockEnd).split("\n");
  const allMatch = lines.every((line) => rule.matches(line));
  const nextLines = lines.map((line, index) =>
    allMatch ? rule.strip(line) : rule.add(rule.matches(line) ? rule.strip(line) : line, index),
  );
  const block = nextLines.join("\n");
  return {
    text: text.slice(0, blockStart) + block + text.slice(blockEnd),
    selectionStart: blockStart,
    selectionEnd: blockStart + block.length,
  };
}

/** Applies one toolbar action to `text` with the textarea selection `[start, end)`. */
export function applyMarkdownFormat(
  text: string,
  start: number,
  end: number,
  format: MarkdownFormat,
): FormatResult {
  const from = Math.max(0, Math.min(start, end, text.length));
  const to = Math.min(text.length, Math.max(start, end, from));
  if (format === "link") return insertLink(text, from, to);
  const rule = lineRuleFor(format);
  if (rule) return toggleLines(text, from, to, rule);
  return toggleWrap(text, from, to, format);
}
