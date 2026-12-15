/** Human-readable size: "12 B", "2.0 KB", "1.5 MB". */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(1)} MB`;
}

/**
 * The file name of a `Content-Disposition` header, or `fallback` when it names none. The RFC 5987
 * `filename*=UTF-8''...` form wins (it keeps spaces and non-ASCII characters); the plain
 * `filename` is the fallback.
 */
export function fileNameFromDisposition(disposition: string | null, fallback: string): string {
  const extended = disposition?.match(/filename\*\s*=\s*([^']*)'[^']*'([^;]+)/i);
  if (extended) {
    try {
      const decoded = decodeURIComponent(extended[2].trim().replace(/^"|"$/g, ""));
      if (decoded) return decoded;
    } catch {
      // A malformed escape: use the plain filename below.
    }
  }
  const match = disposition?.match(/(?:^|[;\s])filename\s*=\s*"?([^";]+)"?/i);
  return match?.[1] ?? fallback;
}
