import type {
  LinkDefaults,
  LinkStyle,
  ResolvedLinkStyle,
  SavedLinkStyle,
} from "../types/styles";
import type { AppliedLayout } from "../types/layout";
import type { DiagramLink } from "../types/topology-map";
import { endName, linkRefs, matchLinkStyles } from "./link-identity";

const DEFAULTS: LinkDefaults = {
  labels: "one",
  direction: "level",
  line: "solid",
  color: "default",
  shape: "smoothstep",
};

/**
 * How one link is drawn: the built-in look, then what a rule says about the link, then what the
 * user set. Canvas, SVG export and panel all ask here.
 */
export function resolveLinkStyle(
  link: DiagramLink,
  own: LinkStyle = {},
  layout: AppliedLayout | null = null,
): ResolvedLinkStyle {
  const [a, b] = linkRefs([link])[0]!.ends;
  const manual = link.via.every((origin) => origin === "manual");
  return {
    labels: own.labels ?? DEFAULTS.labels,
    line: own.line ?? (manual ? "dotted" : DEFAULTS.line),
    color: own.color ?? DEFAULTS.color,
    // A layout template draws straight lines.
    shape: own.shape ?? (layout ? "straight" : DEFAULTS.shape),
    direction: own.direction ?? DEFAULTS.direction,
    aDirection: own.endDirections?.[endName(a, b)] ?? DEFAULTS.direction,
    bDirection: own.endDirections?.[endName(b, a)] ?? DEFAULTS.direction,
  };
}

/** How every link of the map is drawn, in the order of `links`. */
export function resolveLinkStyles(
  links: DiagramLink[],
  saved: SavedLinkStyle[],
  layout: AppliedLayout | null = null,
): ResolvedLinkStyle[] {
  const found = matchLinkStyles(links, saved);
  return links.map((link, index) =>
    resolveLinkStyle(link, found[index]?.style, layout),
  );
}
