import DOMPurify from "dompurify";

const SANITIZE = {
  USE_PROFILES: { svg: true, svgFilters: true },
  // No links, pictures or embedded markup: a drawing must not lead or load anywhere.
  FORBID_TAGS: ["a", "image", "foreignObject", "script"],
  FORBID_ATTR: ["href", "xlink:href"],
};
// CSS may point only inside the drawing (arrow heads are `url(#id)`).
const OUTSIDE_URL = /url\(\s*(?!["']?#)[^)]*\)/gi;
const CSS_IMPORT = /@import[^;]*;?/gi;

export function sanitizeDiagramSvg(svg: string): string {
  return DOMPurify.sanitize(svg, SANITIZE)
    .replace(CSS_IMPORT, "")
    .replace(OUTSIDE_URL, "none");
}

/**
 * Draws Mermaid source as a sanitized SVG. The library is large, so it is loaded on first use.
 * Only source the server sends in a card may be passed here, never text written by the model.
 */
export async function renderDiagram(
  id: string,
  source: string,
  dark: boolean,
): Promise<string> {
  const { default: mermaid } = await import("mermaid");
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    flowchart: { useMaxWidth: false },
    theme: dark ? "dark" : "default",
    suppressErrorRendering: true,
  });
  const { svg } = await mermaid.render(id, source);
  return sanitizeDiagramSvg(svg);
}
