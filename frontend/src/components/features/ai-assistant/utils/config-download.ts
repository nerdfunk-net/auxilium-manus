import { slugify } from "./download";

/** `<device>-<running|startup>-config.cfg`, with both parts reduced to a safe slug. */
export function configFileName(device: string, kind: string): string {
  return `${slugify(device, "device")}-${slugify(kind, "running")}-config.cfg`;
}

/** "1,204 lines, 38 KB" for the card. */
export function describeSize(lineCount: number, sizeChars: number): string {
  const kb = Math.max(1, Math.round(sizeChars / 1024));
  return `${lineCount.toLocaleString("en-US")} lines, ${kb} KB`;
}
