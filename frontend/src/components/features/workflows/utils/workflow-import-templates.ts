/**
 * Which embedded templates an import creates and which it binds to a template of the same name that
 * already exists here. In the second case the body in the file is NOT imported: the local template
 * runs, whatever it contains.
 */
export interface TemplateImportSummary {
  /** Names that exist here: the local template is used, the file's version is dropped. */
  reuse: string[];
  create: string[];
}

export function summarizeTemplateImport(
  exportedNames: readonly string[],
  existingNames: readonly string[],
): TemplateImportSummary {
  const existing = new Set(existingNames);
  const seen = new Set<string>();
  const summary: TemplateImportSummary = { reuse: [], create: [] };
  for (const name of exportedNames) {
    if (seen.has(name)) continue;
    seen.add(name);
    (existing.has(name) ? summary.reuse : summary.create).push(name);
  }
  return summary;
}
