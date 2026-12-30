/**
 * Write the theme colors into an exported map, so it looks the same in an app that does not
 * resolve CSS variables. The section icon only works on screen and is made invisible.
 */
export function inlineSvgColors(svg: string, tokens: Record<string, string>): string {
  const colors: Record<string, string> = { ...tokens, "mm-note-dot": "none" };
  return svg
    .replace(/<style>[^<]*<\/style>/, "")
    .replace(
      /var\(--(mm-[\w-]+)(?:,[^()]*)?\)/g,
      (_paint, name: string) => colors[name] ?? "currentColor",
    );
}

/** A file name from a device name: letters, digits, dot, dash and underscore only. */
export function svgFileName(title: string): string {
  return `${title.replace(/[^\w.-]+/g, "_") || "config"}.svg`;
}
