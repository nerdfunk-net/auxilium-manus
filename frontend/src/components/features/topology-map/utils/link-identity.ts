/**
 * Which saved setting belongs to which link. The server builds the links anew for every change, so
 * a link is known by the devices and ports at its ends, in either order.
 */
import type {
  LinkEnd,
  LinkRef,
  LinkStyle,
  SavedLinkStyle,
} from "../types/styles";
import type { DiagramLink } from "../types/topology-map";

const lower = (text: string) => text.toLowerCase();

const endsOf = (link: DiagramLink): [LinkEnd, LinkEnd] => [
  { device: lower(link.a), port: lower(link.a_port) },
  { device: lower(link.b), port: lower(link.b_port) },
];

/** An end by its device; a cable from a device to itself needs the port as well. */
export const endName = (end: LinkEnd, other: LinkEnd) =>
  end.device === other.device ? `${end.device}|${end.port}` : end.device;

const pairOf = ({ ends }: LinkRef) =>
  JSON.stringify(ends.map((end) => end.device).sort());

const exactOf = ({ ends, ordinal }: LinkRef) =>
  JSON.stringify([
    ...ends.map((end) => JSON.stringify([end.device, end.port])).sort(),
    ordinal,
  ]);

const portless = ({ ends }: LinkRef) => ends.every((end) => !end.port);

/** A port has one cable, so one common end is enough between the same two devices. */
const sharesPort = (x: LinkRef, y: LinkRef) =>
  pairOf(x) === pairOf(y) &&
  x.ends.some(
    (end) =>
      end.port &&
      y.ends.some((o) => o.device === end.device && o.port === end.port),
  );

export function linkRefs(links: DiagramLink[]): LinkRef[] {
  const seen = new Map<string, number>();
  return links.map((link) => {
    const ref: LinkRef = { ends: endsOf(link), ordinal: 0 };
    if (!portless(ref)) return ref;
    const pair = pairOf(ref);
    const ordinal = seen.get(pair) ?? 0;
    seen.set(pair, ordinal + 1);
    return { ...ref, ordinal };
  });
}

/** The saved setting of every link, each setting used once: the closest matches first. */
export function matchLinkStyles(
  links: DiagramLink[],
  saved: SavedLinkStyle[],
): (SavedLinkStyle | undefined)[] {
  const refs = linkRefs(links);
  const found: (SavedLinkStyle | undefined)[] = refs.map(() => undefined);
  const free = new Set(saved);
  const claim = (matches: (ref: LinkRef, entry: SavedLinkStyle) => boolean) =>
    refs.forEach((ref, index) => {
      if (found[index]) return;
      const entry = [...free].find((candidate) => matches(ref, candidate));
      if (!entry) return;
      found[index] = entry;
      free.delete(entry);
    });

  claim((ref, entry) => exactOf(ref) === exactOf(entry.ref));
  claim((ref, entry) => sharesPort(ref, entry.ref));
  // Port names where there were none (or the reverse): only if there is nothing to mix up.
  claim((ref, entry) => {
    const pair = pairOf(ref);
    return (
      pairOf(entry.ref) === pair &&
      (portless(ref) || portless(entry.ref)) &&
      refs.filter((other, i) => !found[i] && pairOf(other) === pair).length ===
        1 &&
      [...free].filter((other) => pairOf(other.ref) === pair).length === 1
    );
  });
  return found;
}

const merged = (before: LinkStyle, patch: LinkStyle): LinkStyle => ({
  ...before,
  ...patch,
  ...(before.endDirections || patch.endDirections
    ? { endDirections: { ...before.endDirections, ...patch.endDirections } }
    : {}),
});

/** `saved` with `patch` set on the links at `indexes`. */
export function setLinkStyles(
  saved: SavedLinkStyle[],
  links: DiagramLink[],
  indexes: number[],
  patch: LinkStyle,
): SavedLinkStyle[] {
  const refs = linkRefs(links);
  const found = matchLinkStyles(links, saved);
  const changed = new Map(
    indexes.map((index) => {
      const before = found[index];
      const entry = {
        ref: refs[index]!,
        style: merged(before?.style ?? {}, patch),
      };
      return [before ?? entry, entry] as const;
    }),
  );
  const known = new Set(saved);
  return [
    ...saved.map((entry) => changed.get(entry) ?? entry),
    ...[...changed]
      .filter(([before]) => !known.has(before))
      .map(([, entry]) => entry),
  ];
}

/** `saved` without the settings of the links at `indexes`. */
export function resetLinkStyles(
  saved: SavedLinkStyle[],
  links: DiagramLink[],
  indexes: number[],
): SavedLinkStyle[] {
  const found = matchLinkStyles(links, saved);
  const dropped = new Set(indexes.map((index) => found[index]));
  return saved.filter((entry) => !dropped.has(entry));
}

/** Where the links of `refs` are in `links` now. */
export function selectedLinkIndexes(
  links: DiagramLink[],
  refs: LinkRef[],
): number[] {
  const found = matchLinkStyles(
    links,
    refs.map((ref) => ({ ref, style: {} })),
  );
  return found.flatMap((entry, index) => (entry ? [index] : []));
}
