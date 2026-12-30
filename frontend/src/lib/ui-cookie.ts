/** Cookies for layout preferences the server needs for its first render. Never for secrets. */
export function writeUiCookie(name: string, value: string): void {
  document.cookie = `${name}=${value}; path=/; max-age=31536000; samesite=lax`;
}
