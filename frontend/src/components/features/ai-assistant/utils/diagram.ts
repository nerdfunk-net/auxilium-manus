export interface DiagramProposalData {
  format: "mermaid";
  title: string;
  source: string;
}

/** A playbook file is at most 16,000 characters, chart included. */
const MAX_SOURCE_CHARS = 20_000;
/** The playbook loader's title limit; it keeps the saved summary far below its own limit. */
const MAX_TITLE_CHARS = 120;

export function parseDiagramProposal(
  input: object,
): DiagramProposalData | null {
  const { format, title, source } = input as Record<string, unknown>;
  if (
    format !== "mermaid" ||
    typeof title !== "string" ||
    !title.trim() ||
    title.length > MAX_TITLE_CHARS ||
    typeof source !== "string" ||
    !source.trim() ||
    source.length > MAX_SOURCE_CHARS
  ) {
    return null;
  }
  return { format, title, source };
}
