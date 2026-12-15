/** `value` reduced to lower-case letters, digits and single dashes; `fallback` when nothing is left. */
export function slugify(value: string, fallback: string): string {
  return (
    value
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || fallback
  );
}

export { saveTextFile } from "@/lib/file-utils";
