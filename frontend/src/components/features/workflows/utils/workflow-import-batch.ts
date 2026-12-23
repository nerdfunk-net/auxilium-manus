import { toNumericId } from "./workflow-export";
import type { ReferenceTarget } from "./workflow-import";

/**
 * Workflows imported in one gallery batch can point at each other (a stage workflow names its deploy
 * workflow). The target does not exist yet when the user confirms the mapping, so each file of the
 * batch is offered as a virtual target with a negative id, replaced by the real id once the file is
 * created. Pure helpers; the dialog drives the order of the imports.
 */

type BatchRemaps = Record<string, ReadonlyMap<number, ReferenceTarget | null>>;

interface BatchFile {
  name: string;
  canvas_nodes: Record<string, unknown>[];
}

/** The virtual id of the file at `index` of the batch (always negative). */
export function batchTargetId(index: number): number {
  return -(index + 1);
}

export function batchTargets(names: readonly string[]): ReferenceTarget[] {
  return names.map((name, index) => ({ id: batchTargetId(index), name }));
}

function pluginConfigOf(node: Record<string, unknown>): Record<string, unknown> | null {
  const data = node.data;
  if (typeof data !== "object" || data === null) return null;
  const config = (data as Record<string, unknown>).pluginConfig;
  return typeof config === "object" && config !== null ? (config as Record<string, unknown>) : null;
}

/** Indexes of the batch files this file's references were mapped to. */
function dependenciesOf(file: BatchFile, remaps: BatchRemaps): Set<number> {
  const found = new Set<number>();
  for (const node of file.canvas_nodes) {
    const config = pluginConfigOf(node);
    if (!config) continue;
    for (const [configKey, remap] of Object.entries(remaps)) {
      const target = remap.get(toNumericId(config[configKey]));
      if (target && target.id < 0) found.add(-target.id - 1);
    }
  }
  return found;
}

/**
 * The files in an order where every file comes after the batch files it points at. Files in a cycle
 * keep their original relative order (the unresolved reference is then set to empty).
 */
export function orderByBatchDependencies<T extends BatchFile>(files: readonly T[], remaps: BatchRemaps): T[] {
  const deps = files.map((file) => dependenciesOf(file, remaps));
  const done = new Set<number>();
  const ordered: T[] = [];
  const pending = new Set(files.map((_, index) => index));
  while (pending.size > 0) {
    const ready = [...pending].filter((index) => [...deps[index]].every((d) => done.has(d) || !pending.has(d)));
    // A cycle leaves nothing ready: take the first pending file and carry on.
    const next = ready.length > 0 ? ready[0] : [...pending][0];
    pending.delete(next);
    done.add(next);
    ordered.push(files[next]);
  }
  return ordered;
}

/** Replace virtual batch ids by the ids of the workflows created so far; the rest becomes null. */
export function resolveBatchTargets(
  remaps: BatchRemaps,
  createdIds: ReadonlyMap<number, number>,
): Record<string, Map<number, ReferenceTarget | null>> {
  const out: Record<string, Map<number, ReferenceTarget | null>> = {};
  for (const [configKey, remap] of Object.entries(remaps)) {
    const resolved = new Map<number, ReferenceTarget | null>();
    for (const [oldId, target] of remap) {
      if (target && target.id < 0) {
        const created = createdIds.get(target.id);
        resolved.set(oldId, created === undefined ? null : { id: created, name: target.name });
      } else {
        resolved.set(oldId, target);
      }
    }
    out[configKey] = resolved;
  }
  return out;
}

/** Links of `file` to batch files that were not created (skipped or failed): they were saved empty. */
export function countUnresolvedBatchLinks(
  file: BatchFile,
  remaps: BatchRemaps,
  createdIds: ReadonlyMap<number, number>,
): number {
  let count = 0;
  for (const node of file.canvas_nodes) {
    const config = pluginConfigOf(node);
    if (!config) continue;
    for (const [configKey, remap] of Object.entries(remaps)) {
      const target = remap.get(toNumericId(config[configKey]));
      if (target && target.id < 0 && !createdIds.has(target.id)) count += 1;
    }
  }
  return count;
}

export interface GalleryImportResult {
  imported: string[];
  /** Workflows whose name is taken: nothing was written. */
  skipped: string[];
  /** Workflows that raised an error, with the reason the user can act on. */
  failed: { name: string; message: string }[];
  clearedLinks: number;
  warnings?: string[];
}

export function describeGalleryResult(result: GalleryImportResult): string {
  const parts = [`Imported ${result.imported.length} workflow${result.imported.length === 1 ? "" : "s"}`];
  if (result.skipped.length > 0) {
    parts.push(`skipped ${result.skipped.length} (already exist: ${result.skipped.join(", ")})`);
  }
  if (result.failed.length > 0) {
    parts.push(
      `failed: ${result.failed.map((failure) => `${failure.name} (${failure.message})`).join(", ")}`,
    );
  }
  if (result.clearedLinks > 0) {
    parts.push(
      `${result.clearedLinks} references to workflows that were not imported were left empty`,
    );
  }
  const summary = `${parts.join("; ")}.`;
  return result.warnings?.length ? `${summary} ${result.warnings.join(" ")}` : summary;
}
