/**
 * A cheap, stable fingerprint of a text: its length and a djb2 hash. Used only to tell the user
 * "this changed since the proposal was made"; it is not a security hash.
 */
export function hashText(text: string): string {
  let hash = 5381;
  for (let index = 0; index < text.length; index += 1) {
    hash = ((hash << 5) + hash + text.charCodeAt(index)) | 0;
  }
  return `${text.length}:${hash >>> 0}`;
}
